from datetime import date

from run import Reference, check_paper_reference


def test_clearing_close_and_entitlement_exceptions():
    isin = "INE021A01026"
    dates = [
        ("2026-11-04", "2026-11-05", "09:15", "15:35", "18:00"),
        ("2026-11-06", "2026-11-09", "09:15", "15:35", "15:30"),
        ("2026-11-08", "2026-11-09", "14:20", "15:35", "21:00"),
        ("2026-12-07", "2026-12-08", "09:15", "15:45", "18:00")]
    scheduled = [dict(date=date.fromisoformat(d), settlement=date.fromisoformat(t)) for d,t,*_ in dates]
    sessions = [dict(date=d, open=f"{d}T{o}:00+05:30", close=f"{d}T{c}:00+05:30",
                     settlement=f"{t}T{p}:00+05:30") for d,t,o,c,p in dates]
    action = dict(symbol="ASIANPAINT.NS", kind="dividend", amount=5.75, id="fixture-dividend",
                  effective_at=sessions[0]["open"])
    fields = dict(instruments={"ASIANPAINT.NS":isin}, calendar_version="fixture", rules_version="fixture",
                  calendar_source="fixture", settlement_source="fixture", raw_price_source="fixture",
                  actions_source="fixture", actions_complete_through=sessions[-1]["close"], price_basis="raw",
                  sessions=sessions, actions=[action])
    events = [dict(symbol="ASIANPAINT.NS", ex_date=dates[0][0])]
    ids = {"ASIANPAINT.NS":isin, "NIFTYBEES.NS":"INF204KB14I2"}
    def errors(**changes):
        return check_paper_reference(Reference(**{**fields, **changes}), scheduled, ids, events)["errors"]

    assert errors() == []
    early = [*sessions[:-1], {**sessions[-1], "close":"2026-12-07T15:40:00+05:30"}]
    assert "15:45" in errors(sessions=early)[0]
    early_cash = {**sessions[2], "settlement":"2026-11-09T15:30:00+05:30"}
    assert "21:00" in errors(sessions=[*sessions[:2], early_cash, sessions[3]])[0]
    assert any("exclude non-trading" in e for e in errors(sessions=sessions[1:]))
    assert any("differ" in e for e in errors(actions=[]))
    assert any("payment window" in e for e in errors(actions=[{**action, "pay_at":"2026-11-05T09:15:00+05:30"}]))
    assert any("different closes" in e for e in errors(instruments=ids))
    assert any("ISIN" in e for e in errors(instruments={"ASIANPAINT.NS":"INE000000001"}))
    etf_sessions = [{**s, "close":s["date"]+"T15:30:00+05:30"} for s in sessions]
    assert errors(instruments={"NIFTYBEES.NS":ids["NIFTYBEES.NS"]}, sessions=etf_sessions, actions=[]) == []
