"""Independent loss, pricing, clock and byte-replay checks for the scenario report."""
from datetime import timedelta
from fractions import Fraction
from math import erf, exp, floor, log, sqrt
import json
import subprocess
import sys

import numpy as np
import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import candidate_rank, decisions, forecast, scenario_risk as risk, snapshots, tape


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    folder = tmp_path_factory.mktemp("risk")
    store = Store(folder)
    primary = snapshots.publish(store,SyntheticChain(),"weekly","fresh")
    secondary = snapshots.publish(store,SyntheticChain(),"monthly","fresh")
    chosen = next(x.instrument.contract for x in primary.chain.legs
                  if x.instrument.side=="CE" and x.instrument.strike==25000)
    q = tape.Request(anchor=primary.id,contract=chosen,latency="regular")
    frame = tape.create(store,q)
    ev = decisions.path(store,frame.id)
    other = snapshots.package(store,secondary.id)
    frozen = candidate_rank.freeze(ev,other,30)
    files = {k:folder/(k+".json") for k in ("rank","tape","companion")}
    files["tape"].write_bytes(tape.export(store,frame.id))
    files["companion"].write_bytes(canonical(other.model_dump(mode="json")).encode())
    files["rank"].write_bytes(canonical(frozen.model_dump(mode="json")).encode())
    return folder,store,q,ev,other,frozen,files


def test_signed_tail_mass_is_not_average_above_var():
    assert risk.var_es([0,0,1,4,5],Fraction(7,10))==(4,Fraction(14,3))
    assert risk.var_es(list(range(1,21)))==(19,Fraction(20))
    assert risk.var_es([2]*3+[5]*20)==(5,Fraction(5))
    assert risk.var_es([-20,-11,-7])==(-7,Fraction(-7))
    zero = risk.summarize([0,0,0],12,0)
    assert zero.loss_es95_inr==zero.loss_var95_inr==0 and zero.modeled_probability_flat==1
    assert zero.modeled_probability_positive==0
    with pytest.raises(ValueError,match="loss floor"):
        risk.summarize([-13],12,0)


def cdf(x):
    return .5*(1+erf(x/sqrt(2)))


def fair(s,k,t,r,q,v,side):
    pre = s*exp(-q*t)
    bond = k*exp(-r*t)
    d1 = (log(pre/bond)+v*v*t/2)/(v*sqrt(t))
    d2 = d1-v*sqrt(t)
    return pre*cdf(d1)-bond*cdf(d2) if side=="CE" else bond*cdf(-d2)-pre*cdf(-d1)


def test_hand_oracle_for_grid_seeded_tail_and_costs(setup):
    _,_,_,_,_,frozen,_ = setup
    cfg = risk.Settings(paths=256,seed=112,iv_std_at_15_minutes=.013,spot_iv_correlation=-.6)
    out = risk.evaluate(frozen,cfg)
    assert out.body.signal=="NO SIGNAL" and out.body.execution=="disabled"
    assert len(out.body.candidates)==12 and out.body.cash_loss_es95_inr==0
    assert all(h.summary is not None for candidate in out.body.candidates for h in candidate.horizons)
    issue = frozen.book.pairs[0].issue
    p30 = next(p for p in forecast.issue(issue.closes,decisions.INSTALLED) if p.horizon==30)
    est = next(e for e in p30.estimates if e.model=="ewma")
    for side_index in (0,1):
        leg = issue.terms.legs[side_index]
        instrument = leg.instrument
        data = out.body.candidates[side_index]
        h = data.horizons[2]
        assert h.minutes==30 and len(h.grid)==9
        price = issue.legs[side_index].quote.ask
        tick = instrument.tick
        qty = instrument.lot*instrument.multiplier
        entry_p = (round(price*100)+round(tick*100))*qty+4000
        assert data.stressed_entry_debit_with_roundtrip_fees_inr==entry_p/100
        tau = (instrument.expiry-h.due).total_seconds()/(365*86400)
        def oracle(z, iv_shift):
            vol = max(.01,leg.iv+iv_shift)
            spot = issue.closes[-1].spot*exp(est.mean_log+est.sigma*float(z))
            b = fair(spot,instrument.strike,tau,issue.terms.rate,issue.terms.dividend,vol,instrument.side)
            exit_p = max(0,floor(b/tick)-leg.anchor_half_ticks-1)*round(tick*100)
            return spot,vol,exit_p,exit_p*qty-entry_p
        for row in h.grid:
            spot,vol,bid,pnl = oracle(row.spot_z,row.iv_shock_points/100)
            assert row.model_exit_bid_inr_per_unit==bid/100 and row.model_net_inr==pnl/100
            assert row.spot==pytest.approx(spot) and row.annual_iv==pytest.approx(vol)
            assert row.remaining_years==tau
        for candidate in (row for row in h.grid if row.spot_z==0):
            assert candidate.remaining_years<data.horizons[0].grid[0].remaining_years
        assert [r.model_net_inr for r in h.grid if r.spot_z==0] == sorted(
                r.model_net_inr for r in h.grid if r.spot_z==0)
        a,b = np.random.Generator(np.random.PCG64(112)).standard_normal((2,256))
        losses = sorted(-oracle(z,.013*sqrt(2)*(-.6*z+.8*w))[3] for z,w in zip(a,b))
        # Top 5% of 256 has mass 12.8. Compute it manually without the module's tail routine.
        assert h.summary.loss_var95_inr==losses[243]/100
        expected = (sum(losses[-12:])+.8*losses[-13])/12.8/100
        assert h.summary.loss_es95_inr==pytest.approx(expected,abs=1e-10)
        assert h.summary.loss_es95_inr>=h.summary.loss_var95_inr
        assert h.summary.mean_net_inr==pytest.approx(-np.mean(losses)/100)
        assert h.summary.modeled_probability_positive==sum(l<0 for l in losses)/256
        assert h.summary.worst_net_inr>=h.summary.loss_floor_inr==-entry_p/100


def test_missing_receipt_and_warmup_have_no_hypothetical_money(setup):
    _,store,q,_,other,_,_ = setup
    late_frame = tape.create(store,q.model_copy(update={"latency":"delayed"}))
    ev = decisions.path(store,late_frame.id)
    frozen = candidate_rank.freeze(ev,other,17)
    artifact = risk.evaluate(frozen,risk.Settings(paths=256))
    assert len(artifact.body.candidates)==12
    for row in artifact.body.candidates:
        for h in row.horizons:
            assert h.summary is None and not h.grid and "warmup" in h.reasons
            assert ("missing_quote" in h.reasons)==(row.side=="CE")
        if row.side=="CE":
            assert row.stressed_entry_debit_with_roundtrip_fees_inr is None


def test_synthetic_rerun_never_uses_later_tape(setup):
    _,_,_,ev,other,frozen,_ = setup
    i = 131
    new_spot = ev.samples[i].spot.model_copy(update={"value":27000.})
    altered = ev.model_copy(update={
        "samples":(*ev.samples[:i],ev.samples[i].model_copy(update={"spot":new_spot}),*ev.samples[i+1:]),
    })
    assert candidate_rank.freeze(altered,other,30)==frozen
    r = risk.evaluate(frozen,risk.Settings(paths=256))
    altered_r = risk.evaluate(candidate_rank.freeze(altered,other,30),risk.Settings(paths=256))
    assert altered_r==r
    assert risk.evaluate(frozen,risk.Settings(paths=256,spot_iv_correlation=.8)).id!=r.id
    assert all(h.due==frozen.book.cutoff+timedelta(minutes=h.minutes)
               for candidate in r.body.candidates for h in candidate.horizons)


def test_cli_replays_and_rejects_forged_report_and_outcome_review(setup):
    folder,_,_,ev,other,frozen,f = setup
    dest = folder/"scenario-risk.json"
    cmd = [sys.executable,"-B","-m","monument.scenario_risk"]
    src = ["--rank",str(f["rank"]),"--tape",str(f["tape"]),"--companion",str(f["companion"])]
    write = json.loads(subprocess.check_output(cmd+["build",*src,"--paths","256","--output",str(dest)]))
    verify = json.loads(subprocess.check_output(cmd+["verify",*src,"--report",str(dest)]))
    assert verify==write and write["candidates"]==12 and write["modeled_horizons"]==48
    modified = risk.Package.model_validate_json(dest.read_bytes())
    rows = list(modified.body.candidates)
    h = rows[0].horizons[0]
    change = h.model_copy(update={"summary":h.summary.model_copy(update={"loss_es95_inr":-99.})})
    rows[0] = rows[0].model_copy(update={"horizons":(change,*rows[0].horizons[1:])})
    body = modified.body.model_copy(update={"candidates":tuple(rows)})
    forged = folder/"forged-risk.json"
    forged.write_bytes(canonical(risk.Package(id=decisions.key(risk.KIND,body),body=body).model_dump(mode="json")).encode())
    bad = subprocess.run(cmd+["verify",*src,"--report",str(forged)],capture_output=True,text=True)
    assert bad.returncode!=0 and "bytes differ" in bad.stderr
    review = folder/"review.json"
    review.write_bytes(canonical(candidate_rank.reveal(frozen,ev,other).model_dump(mode="json")).encode())
    invalid = subprocess.run(cmd+["verify","--rank",str(review),*src[2:],"--report",str(dest)],
                             capture_output=True,text=True)
    assert invalid.returncode!=0 and "not the outcome review" in invalid.stderr
