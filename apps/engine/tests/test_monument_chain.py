"""Offline controls for the first Monument snapshot. No provider or order calls."""
import json
import math
import sqlite3
import subprocess
import sys
from statistics import NormalDist

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import flagship_api
from data.index_chain import Capture
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument.snapshots import KIND, compute, package, publish, read, replay
from qresearch.index_options import european, invert


def reference(level, strike, years, rate, vol, side, dividend, forward):
    df = math.exp(-rate * years)
    f = level if forward else level * math.exp((rate - dividend) * years)
    sign = 1 if side == "CE" else -1
    if not years * vol:
        return df * max(sign * (f - strike), 0.)
    width = math.sqrt(years) * vol
    z = math.log(f / strike) / width
    norm = NormalDist().cdf
    return sign * df * (f * norm(sign * (z + width / 2)) - strike * norm(sign * (z - width / 2)))


@pytest.mark.parametrize("rate", [-.01, 0., .05])
@pytest.mark.parametrize("vol", [0., .2, .4])
@pytest.mark.parametrize("years", [0., 1e-6, 1.])
@pytest.mark.parametrize("forward", [False, True])
def test_price_parity_monotonicity_and_convexity(rate, vol, years, forward):
    q = 0 if forward else .017
    df = math.exp(-rate * years)
    pv = 100 * (df if forward else math.exp(-q * years))
    calls = []
    for k in range(20, 181, 10):
        c, p = [european(100, k, years, rate, vol, side, dividend=q, forward=forward)
                for side in ("CE", "PE")]
        for side, price in [("CE", c.price), ("PE", p.price)]:
            assert abs(price - reference(100, k, years, rate, vol, side, q, forward)) < 1e-9
        assert abs(c.price - p.price - pv + k * df) < 1e-9
        assert max(0., pv - k * df) - 1e-9 <= c.price <= pv + 1e-9
        calls.append(c.price)
    assert all(a + 1e-9 >= b for a, b in zip(calls, calls[1:]))
    assert all(a + c + 1e-9 >= 2*b for a, b, c in zip(calls, calls[1:], calls[2:]))


@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("forward", [False, True])
def test_greeks_units_and_inverse(side, forward):
    q = 0. if forward else .02
    terms = [100., 101., .8, .05, .2]
    model = european(*terms, side, dividend=q, forward=forward)
    for scale in (1., .5, .25):
        for idx, greek, unit in [(0, "delta", 1), (2, "theta_day", -365),
                                 (3, "rho_pct", 100), (4, "vega_pct", 100)]:
            h = (.02 if idx == 0 else .0001) * scale
            lo, hi = terms.copy(), terms.copy()
            lo[idx] -= h
            hi[idx] += h
            a, b = [reference(*args, side, q, forward) for args in (lo, hi)]
            assert abs(getattr(model, greek) - (b-a) / (2*h*unit)) < 2e-7
            if idx == 0:
                assert abs((a + b - 2*model.price) / h**2 - model.gamma) < 2e-8
    if not forward:
        fit = invert(model.price, *terms[:4], q, side)
        assert abs(fit.iv - .2) < 1e-10 and abs(fit.residual) <= 1e-9


def test_boundaries():
    assert abs(european(100, 100, 1, .05, .2, "CE").price - 10.450583572185565) < 1e-9
    assert european(100, 100, 0, .05, .2, "CE").theta_day is None
    assert european(100, 100, 1, 0, 0, "PE").gamma is None
    assert invert(0, 100, 100, 1, 0, 0, "CE").status == "low_vega"
    assert invert(100, 100, 100, 1, .05, 0, "CE").status == "bounds"
    assert invert(1, 100, 50, 1, .05, 0, "CE").status == "bounds"
    assert invert(1, 100, 100, 0, 0, 0, "CE").status == "expired"
    assert invert(99, 100, 100, .01, 0, 0, "CE").status == "unbracketed"
    with pytest.raises(ValueError):
        european(100, 100, -1e6, 0, .2, "PE", dividend=.5)


def sample():
    return SyntheticChain().snapshot("weekly", "fresh").model_dump(mode="json")


def checked(data):
    return Capture.model_validate_json(canonical(data))


@pytest.mark.parametrize("field,value", [
    ("event", "2026-12-14T05:00:01Z"), ("received", "2026-12-14T05:00:00.000001Z"),
    ("received", "2026-12-14T05:00:00"), ("event", "2026-12-14T04:59:59.990Z"),
    ("symbol", "OTHER"), ("bid_size", -1), ("oi", -1), ("instrument_version", "a"*64),
    ("volume", 2.5), ("ask", float("inf")), ("sequence", 1),
])
def test_reject_bad_observation(field, value):
    data = sample()
    data["quotes"][0][field] = value
    with pytest.raises(ValueError):
        checked(data)


@pytest.mark.parametrize("field,value", [
    ("expiry", "2026-12-19T00:00:00Z"), ("known_until", "2026-12-14T05:00:00Z"),
    ("known_from", "2026-12-14T05:00:01Z"), ("parent", "OTHER"), ("lot", 0),
])
def test_master_rejected(field, value):
    data = sample()
    data["contracts"][0][field] = value
    with pytest.raises(ValidationError):
        checked(data)


def test_master_ambiguity_duplicate_clock_and_quality():
    data = sample()
    data["contracts"][0] = data["contracts"][1]
    with pytest.raises(ValueError, match="Ambiguous"):
        checked(data)
    data = sample()
    data["quotes"].append(data["quotes"][0])
    with pytest.raises(ValueError, match="Duplicate quote"):
        checked(data)
    data = sample()
    data["spot"]["value"] = 25025.
    for q in data["quotes"]:
        q.update(oi=0, prior_oi=None)
    chain = compute(checked(data)).result
    assert chain.atm == 25000 and chain.pcr is None and chain.pcr_reason == "zero_call_oi"
    assert all(leg.oi_change is None for leg in chain.legs)
    data["quotes"][0].update(bid=7.015, ask_size=0)
    data["quotes"][1].update(bid=None, volume=None)
    data["quotes"][2].update(event="2026-12-14T04:59:57Z", traded=None, last=None)
    data["quotes"][3].update(event="2026-12-14T04:59:56.999999Z", traded=None, last=None)
    legs = compute(checked(data)).result.legs
    assert set(legs[0].reasons) == {"missing_liquidity", "off_tick"}
    assert set(legs[1].reasons) == {"incomplete_book", "missing_activity"}
    assert not legs[2].reasons and "stale_quote" in legs[3].reasons
    data["spot"]["event"] = "2026-12-14T04:59:56Z"
    chain = compute(checked(data)).result
    assert chain.atm is None and not chain.usable and not chain.analysis_ready


def test_immutable_recovery_and_replay(tmp_path):
    db = Store(tmp_path)
    provider = SyntheticChain()
    original = publish(db, provider, "weekly", "fresh")
    assert publish(db, provider, "weekly", "fresh") == original
    assert original.chain.analysis_ready and original.chain.expected == original.chain.usable == 42
    oi = {s: sum(x.quote.oi for x in original.chain.legs if x.instrument.side == s)
          for s in ["CE", "PE"]}
    assert original.chain.pcr == oi["PE"] / oi["CE"]
    for case, reason in [("stale", "stale_quote"), ("partial", "missing_quote"),
                         ("crossed", "crossed_book")]:
        bad = publish(db, provider, "weekly", case)
        assert bad.chain.usable == 41 and not bad.chain.analysis_ready and bad.chain.pcr is None
        leg, = [x for x in bad.chain.legs if x.reasons]
        assert reason in leg.reasons and leg.mid_fit is None
    recovered = publish(db, provider, "weekly", "recovered")
    assert recovered.chain.analysis_ready and recovered.id != original.id
    assert read(Store(tmp_path), original.id) == original
    with pytest.raises(sqlite3.IntegrityError):
        with db.db() as con:
            con.execute("UPDATE artifacts SET body='{}'")
    doc = package(db, original.id).model_dump(mode="json")
    assert replay(canonical(doc).encode()).id == original.id
    doc["body"]["result"]["pcr"] = 200.
    with pytest.raises(ValueError, match="digest"):
        replay(canonical(doc).encode())
    doc["id"] = digest(dict(kind=KIND, body=doc["body"]))
    with pytest.raises(ValueError, match="Recomputed"):
        replay(canonical(doc).encode())


def test_gateway_only_api_and_clean_process(tmp_path, monkeypatch):
    db = Store(tmp_path)
    monkeypatch.setattr(flagship_api, "_store", db)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "test-private-value")
    client = TestClient(flagship_api.app)
    path = "/api/research/monument/snapshots"
    assert client.get(path + "/" + "0"*64).status_code == 403
    client.headers["x-q-engine-token"] = "test-private-value"
    data = dict(provider="synthetic-v1", cycle="monthly", scenario="fresh")
    for extra in [dict(execution="live"), dict(cycle="unknown"), dict(symbol="OTHER")]:
        assert client.post(path, json={**data, **extra}).status_code == 422
    assert client.post(path, json={**data, "provider": "fyers"}).status_code == 409
    assert client.get(path + "/bad").status_code == 422
    assert client.get(path + "/" + "0"*64).status_code == 404
    response = client.post(path, json=data)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    key = response.json()["id"]
    assert client.get(path + "/" + key).json() == response.json()
    assert client.post(path + "/orders", json=data).status_code == 405
    raw = client.get(f"{path}/{key}/export").content
    assert b"test-private-value" not in raw
    archive = tmp_path / "chain.json"
    archive.write_bytes(raw)
    verified = subprocess.check_output([sys.executable, "-m", "monument.snapshots", str(archive)])
    assert json.loads(verified)["id"] == key
    monkeypatch.setattr(db, "put", lambda *_: (_ for _ in ()).throw(sqlite3.OperationalError("disk")))
    assert client.post(path, json=data).status_code == 503
    assert client.get(path + "/" + key).status_code == 200
