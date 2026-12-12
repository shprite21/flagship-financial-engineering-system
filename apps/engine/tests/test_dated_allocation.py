from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qresearch.dated_allocation import DatedAllocationConfig, allocation_decision, dated_allocation, payroll_at
from qresearch.membership import MembershipBook
from qresearch.membership import MembershipAuditConfig, membership_audit
from qresearch.integrity import assess
from qresearch.service import check_history_use
from qresearch.survivorship import SurvivorshipConfig, survivorship_lab


INPUTS = Path(__file__).resolve().parents[3]/"research/validation/dated-allocation"


def fixture():
    protocol, archive = [json.loads((INPUTS/name).read_text()) for name in ("protocol.json","sources.json")]
    dates = [str(t.date()) for t in pd.bdate_range("2020-08-19","2020-10-30") if str(t.date()) != "2020-09-07"]
    # Price sequence created for independent accounting tests.
    frame = pd.DataFrame({"date": dates, "XOM": 100.+np.arange(len(dates))%11, "CVX": 80.-np.arange(len(dates))%5})
    source = {"kind":"Dated payroll and Dow energy archive", "session_closes":[s+"T20:00:00Z" for s in dates],
              "protocol":protocol,"archive":archive,"integrity_checks":[]}
    return dict(assets=["CVX","XOM"], source=source, limitations=[]), frame


def test_membership_uses_both_clocks_and_preserves_old_revisions():
    history, _ = fixture()
    events = history["source"]["archive"]["events"]
    ids = [e["instrument_id"] for e in events[:2]]
    events.append({**events[-1],"available_at":"2020-09-01T21:00Z","effective_at":"2020-09-03T13:30Z"})
    book = MembershipBook(events, ids)
    at = datetime.fromisoformat
    def state(effective, known):
        return book.snapshot(at(effective+"T20:00Z"),at(known+"T20:00Z"))[ids[1]]
    assert state("2020-08-31","2020-08-24") is None
    assert state("2020-08-28","2020-08-28").state == "member"
    assert state("2020-08-31","2020-08-28").state == "removed"
    assert state("2020-09-02","2020-09-02").state == "member"
    assert state("2020-09-03","2020-09-02").state == "removed"
    with pytest.raises(ValueError, match="Duplicate"):
        MembershipBook([*events,events[-1]],ids)
    event = {**events[-1],"state":"delisted"}
    rows = MembershipBook([event],ids).ledger(at("2020-09-04T20:00Z"),at("2020-09-04T20:00Z"))
    assert rows[1]["unvalued_exit"]
    with pytest.raises(ValueError, match="fixed-universe"):
        check_history_use("macro-allocation", {"source":{"fixed_membership_eligible":False}})


def test_release_vintage_hand_check_and_null_or_stale_fallback():
    h,_ = fixture()
    releases = h["source"]["archive"]["releases"]
    at = datetime.fromisoformat
    before = payroll_at(releases, at("2020-09-04T12:29Z"),45)
    after = payroll_at(releases, at("2020-09-04T12:30Z"),45)
    assert (before["value"],after["value"]) == (1763,1371)
    assert after["visible_estimates"]["2020-07"] == 1734
    assert payroll_at(releases, at("2020-12-01T12:00Z"),45)["status"] == "stale"
    releases[-1]["values"]["2020-09"] = None
    assert payroll_at(releases, at("2020-10-03T12:00Z"),45)["status"] == "missing value"


def test_all_trials_reconcile_and_future_perturbation():
    h, frame = fixture()
    c = DatedAllocationConfig()
    out = dated_allocation(c,h,frame)["results"]
    assert len(out["Policy comparisons"]["trials"]) == 24
    decisions = out["Decision coverage"]["decisions"]
    assert len(decisions) == 44 and all(r["fill_session"] > r["date"] for r in decisions)
    assert next(r["eligible_assets"] for r in decisions if r["date"]=="2020-08-28") == "CVX"
    for fold,(start,stop) in enumerate(h["source"]["protocol"]["windows"],1):
        for mult in (1,2):
            account = out[f"Window {fold} at {mult}× costs"]
            for policy in ("static","macro","regime","combined"):
                cash, holdings = c.initial_cash, {"CVX":0,"XOM":0}
                for row in account["account_marks"]:
                    if row["policy"] != policy:
                        continue
                    day = row["date"]
                    quotes = frame.loc[frame.date == day].iloc[0]
                    for trade in account["trades"]:
                        if (trade["strategy"],trade["date"],trade["accepted"]) != (policy,day,True):
                            continue
                        q,s = trade["quantity"],trade["asset"]
                        px = quotes[s]*(1+np.sign(q)*mult*3/10000)
                        cash -= q*px+abs(q)*px*mult*2/10000
                        holdings[s] += q
                        assert trade["signal_date"] < day
                        if day >= "2020-08-31" and s == "XOM":
                            assert q < 0
                    assert cash >= 0 and holdings == row["positions"]
                    assert row["equity"] == pytest.approx(cash+sum(n*quotes[s] for s,n in holdings.items()),abs=1e-7,rel=0)
    new_h = deepcopy(h)
    new_h["source"]["archive"]["releases"][-1]["values"]["2020-09"] = 9999
    frame.loc[frame.date >= "2020-10-02","CVX"] *= 1.1
    changed = dated_allocation(c,new_h,frame)["results"]
    assert [r for r in changed["Decision coverage"]["decisions"] if r["date"]<"2020-10-02"] == [
        r for r in decisions if r["date"]<"2020-10-02"]
    assert changed["Window 2 at 2× costs"] == out["Window 2 at 2× costs"]


def test_independent_risk_cap_and_missing_volatility():
    p = np.ones((6,2))*100
    payroll = {"status":"stale","value":-100}
    c = DatedAllocationConfig(maximum_gross=.3)
    weights,_ = allocation_decision(c,p,5,[0,1],payroll)
    assert np.allclose(weights["combined"],[.15,.15])
    weights, info = allocation_decision(c.model_copy(update={"sizing":"inverse_volatility"}),p,5,[0,1],payroll)
    assert sum(weights["combined"]) == 0 and info["sizing_status"].startswith("cash")


@pytest.mark.parametrize("hazard", [0,1])
def test_survival_lab_extremes_and_replay(hazard):
    c = SurvivorshipConfig(securities=20,years=1,seeds=2,annual_drift=0,annual_volatility=0,
                          annual_failure_probability=hazard)
    result = survivorship_lab(c)
    assert result == survivorship_lab(c)
    for row in result["results"]["Universe comparisons"]["trials"]:
        if row["method"]=="point_in_time" and hazard:
            assert row["total_return"] == -1 and row["delisting_loss_initial_capital"] == 1
        else:
            assert row["total_return"] == 0
        assert row["terminal_members"] == (0 if hazard else (5 if row["method"]=="final_index" else 20))


def test_membership_identity_and_unpriced_exit_bounds():
    events = fixture()[0]["source"]["archive"]["events"]
    a,b = [row["instrument_id"] for row in events[:2]]
    base = events[0]
    correction = dict(base, available_at="2020-09-01T13:00Z")
    for rows, ids, reason in [
        ([base],[a,a],"Duplicate persistent"),
        ([base],[b],"missing from"),
        ([base,dict(correction,instrument_id=b)],[a,b],"original instrument"),
        ([dict(base,exit_proceeds_per_share=1)],[a],"Only a delisting"),
    ]:
        with pytest.raises(ValueError,match=reason):
            MembershipBook(rows,ids)
    now = datetime.fromisoformat("2020-09-01T20:00Z")
    with pytest.raises(ValueError,match="UTC offset"):
        MembershipBook([base],[a]).snapshot(now.replace(tzinfo=None),now)
    with pytest.raises(ValueError,match="Conflicting"):
        MembershipBook([base,dict(base,event_id="another")],[a]).snapshot(now,now)
    delisting = dict(correction,event_id="terminal",state="delisted",effective_at="2020-09-01T14:00Z")
    # The newly announced removal is known first. A later announcement covering an older
    # effective date must not replace it in a historical holdings reconstruction.
    late = dict(base,event_id="late",effective_at="2020-08-01T13:00Z",available_at="2020-09-01T15:00Z")
    q = MembershipAuditConfig(universe_name="Fixture",source_coverage="Synthetic history of one exit",
        events=[base,delisting,late],instrument_ids=[a,b],formation_times=[now])
    report = membership_audit(q)["results"]
    assert report["Formation coverage"]["metrics"]["classification"] == "Insufficient historical coverage"
    assert report["Formation coverage"]["formations"][0]["unvalued_exits"] == 1
    assert report["Security history"]["observations"][0]["state"] == "delisted"
    assert membership_audit(q.model_copy(update={"instrument_ids":[a]}))["results"]["Formation coverage"]["metrics"]["classification"] == "Partially verified"
    assert membership_audit(q.model_copy(update={"mode":"synthetic"}))["synthetic"]
    for changes,reason in [({"formation_times":[]},"Supply"),({"formation_times":[now,now]},"increase"),
                           ({"instrument_ids":[str(i) for i in range(1001)],"formation_times":[now]*50},"query size")]:
        with pytest.raises(ValueError,match=reason):
            membership_audit(q.model_copy(update=changes))
    with pytest.raises(InterruptedError):
        membership_audit(q,cancel=lambda:True)


def test_integrity_grades_track_the_actual_coverage():
    normalized = dict(kind="Normalized supplied market observations",decision_time_eligible=False,
        decision_time_limits=["Retrospective receipt"],share_execution_eligible=False,
        share_execution_limits=["No raw marks"])
    for source,expected in [({}, "Unverified"),({"synthetic":True},"Synthetic"),
         ({"metadata":{"survivorship_bias":True}},"Insufficient historical coverage"),
         ({"kind":"Dated payroll and Dow energy archive","integrity_checks":[{"check":"Payroll","finding":"Checked"}]},"Partially verified"),
         (normalized,"Insufficient historical coverage")]:
        assert assess({"source":source})["classification"] == expected
    panel = {"source":dict(normalized,decision_time_eligible=True,share_execution_eligible=True),
        "results":{"Universe membership":{"observations":[{"state":"delisted","unvalued_exit":True}]}}}
    report = assess(panel)
    assert report["classification"] == "Partially verified"
    assert any(r["finding"].startswith("1 instrument-session") for r in report["checks"])
    panel["results"]["Universe membership"]["observations"].append({"state":"unknown"})
    assert assess(panel)["classification"] == "Insufficient historical coverage"


def test_signal_cold_start_inverse_risk_budget_and_protocol_rejections():
    from qresearch.dated_allocation import paired_intervals
    c=DatedAllocationConfig(sizing="inverse_volatility")
    for change, reason in [({"regime_lookback":1},"three prior returns"),({"defensive_exposure":1},"exceeds normal")]:
        with pytest.raises(ValueError,match=reason):
            DatedAllocationConfig(**{**c.model_dump(),**change})
    unavailable=payroll_at([],datetime.fromisoformat("2020-09-01T20:00Z"),45)
    assert unavailable["status"] == "no release"
    increments=np.array([.01,-.03,.02,.01,-.01])
    log_prices=np.r_[0.,increments.cumsum()]
    prices=100*np.exp(np.column_stack([log_prices,2*log_prices]))
    weights,_=allocation_decision(c,prices,5,[0,1],unavailable)
    assert weights["static"] == pytest.approx(c.normal_exposure*np.array([2/3,1/3]))
    assert not allocation_decision(c,prices,3,[0,1],unavailable)[0]["static"].any()
    assert not allocation_decision(c,prices,5,[],unavailable)[0]["static"].any()
    assert paired_intervals([np.array([.01])]) == []
    h,frame=fixture()
    with pytest.raises(InterruptedError):
        dated_allocation(c,h,frame,cancel=lambda:True)
    h["source"]["archive"]["events"][-1]["state"]="suspended"
    with pytest.raises(ValueError,match="untradable exit"):
        dated_allocation(c,h,frame)
    with pytest.raises(InterruptedError):
        survivorship_lab(SurvivorshipConfig(securities=20,years=1,seeds=1), cancel=lambda:True)
    heavy=SurvivorshipConfig(securities=20,years=1,seeds=1,shocks="student_t5")
    assert survivorship_lab(heavy) == survivorship_lab(heavy)
