"""Independent least-squares, clock, exclusion, shape, spread and evidence checks."""
import json
import math
import subprocess
import sys

from fastapi.testclient import TestClient
import numpy as np
import pytest
from scipy.optimize import brentq
from scipy.special import ndtr

import flagship_api
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import smile, snapshots, surface


def pair(scenario="fresh"):
    return [snapshots.compute(SyntheticChain().snapshot(c, scenario)).result for c in ("weekly", "monthly")]


def report(a, b):
    return smile.analyze(a, b, "a" * 64, "b" * 64)


@pytest.mark.parametrize("scenario", ["fresh", "recovered"])
def test_independent_svd_weights_masks_and_spot_delta_wings(scenario):
    a, b = pair(scenario)
    result = report(a, b)
    assert not result.flags
    for chain, fit in zip([a, b], result.fits):
        assert len(fit.nodes) == 42
        assert sum(n.holdout for n in fit.nodes) == 10
        assert all(n.holdout == (n.weight == n.atm_sensitivity == 0.) for n in fit.nodes)
        t = chain.years
        x = np.log([l.instrument.strike / fit.forward for l in chain.legs]) * 100
        design = np.polynomial.polynomial.polyvander(x, 2)
        raw = np.array([min(l.quote.bid_size, l.quote.ask_size) / l.instrument.lot /
                        (t * (l.ask_fit.iv**2 - l.bid_fit.iv**2))**2 if (i//2) % 4 != 2 else 0
                        for i, l in enumerate(chain.legs)])
        w = raw / raw.sum()
        np.testing.assert_allclose(w, [n.weight for n in fit.nodes], rtol=2e-13)
        for key in ("bid", "mid", "ask"):
            y = np.array([getattr(l, key + "_fit").iv for l in chain.legs])**2 * t
            coeff, ss, rank, _ = np.linalg.lstsq(design * np.sqrt(w[:, None]), y * np.sqrt(w), rcond=None)
            assert rank == 3
            if key == "mid":
                np.testing.assert_allclose(coeff, fit.coefficients, atol=1e-15, rtol=0)
                assert fit.objective == pytest.approx(ss[0], rel=1e-8, abs=1e-21)
            else:
                assert getattr(fit, key + "_stress") == pytest.approx(math.sqrt(coeff[0]/t), abs=1e-12)
        gram = design.T @ (w[:, None] * design)
        assert fit.condition == pytest.approx(np.linalg.cond(gram, np.inf), rel=1e-12)
        assert all(n.parity_low <= n.parity_target <= n.parity_high for n in fit.nodes)
        assert fit.test_rmse == pytest.approx(np.sqrt(np.mean([n.residual**2 for n in fit.nodes if n.holdout])))
    short, long = result.fits
    assert result.min_calendar_change > 0
    for i, sl in enumerate(result.slices):
        weight = i / 8
        assert sl.share == weight
        coeff = np.average([short.coefficients, long.coefficients], axis=0, weights=[1-weight, weight])

        def iv(k):
            return math.sqrt(np.polynomial.polynomial.polyval(k*100, coeff) / sl.years)

        assert sl.atm == pytest.approx(iv(0), abs=1e-13)
        assert sl.move_points == pytest.approx(a.spot.value * iv(0) * math.sqrt(sl.years))
        for k, value in zip(result.grid, sl.iv):
            if sl.domain[0] <= k <= sl.domain[1]:
                assert value == pytest.approx(iv(k), abs=1e-13)
            else:
                assert value is None
        for target, wing in ((.25, sl.call25), (-.25, sl.put25)):
            def residual(k):
                v = iv(k) * math.sqrt(sl.years)
                call = ndtr(v/2 - k/v)
                return math.exp(-a.dividend*sl.years) * (call - int(target < 0)) - target

            if residual(sl.domain[0]) * residual(sl.domain[1]) <= 0:
                assert wing == pytest.approx(iv(brentq(residual, *sl.domain)), abs=1e-10)
            else:
                assert wing is None and sl.reversal is None and sl.butterfly is None
    assert result.slices[0].reversal is not None and result.slices[-1].reversal is None
    with pytest.raises(ValueError, match="extrapolation"):
        smile.interpolate(a, result.fits, 1.01)


def test_fixed_weight_jacobian_and_test_pair_exclusion():
    chain = pair()[0]
    original = smile.fit(chain, "a"*64)

    def bump(i, step):
        legs = list(chain.legs)
        item = legs[i]
        fit = item.mid_fit.model_copy(update=dict(iv=item.mid_fit.iv + step))
        legs[i] = item.model_copy(update=dict(mid_fit=fit))
        return smile.fit(chain.model_copy(update=dict(legs=tuple(legs))), "a"*64)

    for i in [0, 4, 5, 18, 21, 41]:
        node = original.nodes[i]
        plus, minus = bump(i, 1e-6), bump(i, -1e-6)
        derivative = (math.sqrt(plus.coefficients[0]/chain.years) - math.sqrt(minus.coefficients[0]/chain.years)) / 2e-6
        assert derivative == pytest.approx(node.atm_sensitivity, abs=1e-9)
        if node.holdout:
            assert plus.coefficients == minus.coefficients == original.coefficients


def test_violations_calendar_minimum_and_degenerate_inputs():
    checks = smile.quote_checks([90, 100, 110, 120], [110, 4, 5, 1], 100, .97, "CE")
    assert "bound" in checks[0] and "vertical" in checks[1] and "vertical" in checks[2]
    assert "convexity" in checks[3]
    assert smile.minimum([.5, -2, 1], (-.02, .02)) == pytest.approx((-.5, .01))
    with pytest.raises(ValueError, match="Unidentified"):
        smile.inverse([[1., 1., 1.]] * 3)
    with pytest.raises(ValueError, match="conditioned"):
        smile.inverse([[1., 0., 0.], [0., 1., 0.], [0., 0., 1e-10]])
    a, b = pair()
    for bad in (dict(cutoff=a.spot.received), dict(dividend=.02), dict(cycle="weekly"), dict(years=1.)):
        with pytest.raises(ValueError, match="Incompatible"):
            report(a, b.model_copy(update=bad))
    # A visibly shifted held-out call violates parity. Never repair the raw premium.
    legs = list(a.legs)
    q = legs[4].quote
    quote = q.model_copy(update=dict(bid=q.bid+12, ask=q.ask+12))
    legs[4] = legs[4].model_copy(update=dict(quote=quote, mid=legs[4].mid+12))
    bad = report(a.model_copy(update=dict(legs=tuple(legs))), b)
    assert "quote_parity" in bad.flags and bad.fits[0].nodes[4].mid == legs[4].mid
    # Make long-dated total variance collapse. Test classification, not just the minimum helper.
    low = []
    for l in b.legs:
        bands = {key: getattr(l, key).model_copy(update=dict(iv=getattr(l, key).iv/5))
                 for key in ("bid_fit", "mid_fit", "ask_fit")}
        low.append(l.model_copy(update=bands))
    assert "calendar" in report(a, b.model_copy(update=dict(legs=tuple(low)))).flags


@pytest.mark.parametrize("scenario", ["stale", "crossed", "partial"])
def test_no_study_for_unusable_quotes(tmp_path, scenario):
    db = Store(tmp_path)
    s = snapshots.publish(db, SyntheticChain(), "weekly", scenario)
    with pytest.raises(ValueError, match="complete"):
        surface.create(db, surface.Request(anchor=s.id))
    with db.db() as con:
        assert not con.execute("SELECT 1 FROM artifacts WHERE kind=?", (surface.KIND,)).fetchone()


def test_api_recomputation_and_no_companion_capture(tmp_path, monkeypatch):
    store = Store(tmp_path)
    anchor = snapshots.publish(store, SyntheticChain(), "monthly", "recovered")
    monkeypatch.setattr(flagship_api, "_store", store)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "surface-test-only")
    api = TestClient(flagship_api.app)
    url = "/api/research/monument/surfaces"
    body = {"anchor": anchor.id}
    assert api.post(url, json=body).status_code == 403
    api.headers["x-q-engine-token"] = "surface-test-only"
    for unexpected in (dict(provider="external"), dict(orders=True), dict(rate=.02)):
        assert api.post(url, json={**body, **unexpected}).status_code == 422
    assert api.post(url, json={"anchor": "1"*64}).status_code == 404
    first = api.post(url, json=body).json()
    assert first == api.post(url, json=body).json()
    assert first["report"]["fits"][1]["snapshot"] == anchor.id
    assert first["execution"] == "disabled" and "weekly" not in first
    with store.db() as con:
        for kind in [snapshots.KIND, surface.KIND]:
            assert con.execute("SELECT count(*) FROM artifacts WHERE kind=?", (kind,)).fetchone()[0] == 1
    path = url + "/" + first["id"] + "/export"
    raw = api.get(path).content
    assert raw == surface.export(Store(tmp_path), first["id"])
    assert b"surface-test-only" not in raw
    file = tmp_path / "study.json"
    file.write_bytes(raw)
    cli = [sys.executable, "-B", "-m", "monument.surface", str(file)]
    assert json.loads(subprocess.check_output(cli, timeout=30))["verified"]
    for field in ("report", "weekly", "source"):
        data = json.loads(raw)["body"]
        if field == "report":
            data["report"]["slices"][4]["atm"] += .01
        elif field == "weekly":
            data["weekly"]["body"]["inputs"]["quotes"][0]["bid"] += .05
        else:
            data["source"] = "1"*64
        altered = canonical(dict(id=digest(dict(kind=surface.KIND, body=data)), body=data)).encode()
        with pytest.raises(ValueError, match="recomputation"):
            surface.replay(altered)
    file.write_bytes(raw + b" ")
    assert subprocess.run(cli, capture_output=True, timeout=30).returncode == 2
    monkeypatch.setattr(surface, "INSTALLED", "0"*64)
    assert api.get(path).status_code == 409
    assert api.post(url, json=body).status_code == 409
