from datetime import date

import json
import pytest
from run import HERE, Reference, check_paper_reference, verify_extension
from capture import EXTENDED_SESSION, LAST_SESSION, daily_sources


def test_publisher_windows_match_pinned_receipts_and_calendar():
    from run import utc
    from identity_windows import STORE, build_windows
    published = json.loads((HERE / 'publisher-warmup.json').read_bytes())
    earlier = json.loads((HERE / 'warmup-receipts.json').read_bytes())
    recent = json.loads((HERE / 'result-2026-12-11.json').read_bytes())
    rows = published['sessions']
    assert [r['number'] for r in rows] == list(range(2026234, 2026099, -1))
    assert [r['date'] for r in rows] == sorted({r['date'] for r in rows}, reverse=True)
    for row, original in zip(rows[:70], recent['sessions'], strict=True):
        assert all(row[k] == original[k] for k in ('date','number','settlement','schedule_url'))
    for row in rows[70:]:
        assert row['cash_received'] == earlier['close-'+row['date']]['captured_utc']
        assert row['press_received'] == earlier['press-'+row['date']]['captured_utc']
    for row in rows:
        assert all(utc(row[k]).date().isoformat() >= row['date'] for k in ('cash_received','press_received'))
        assert row['open_ist'] == ('14:20' if row['date']=='2026-11-08' else '09:15')
        assert row['etf_close_ist'] == '15:30'
        assert row['stock_close_ist'] == ('15:30' if row['date'] <= '2026-07-31' else
                                         '15:35' if row['date'] <= '2026-12-04' else '15:45')
    auction = json.loads((HERE/'auction-receipts.json').read_bytes())
    assert auction['CMTR74466']['url'] == published['auction_rule']
    assert {k for k in auction if k.startswith('derivatives-')} == {
        'derivatives-'+r['date'] for r in rows if r['date'].startswith('2026-08-')}
    assert published['authenticated_fyers_observations'] == 0
    for name, count in [('stocks',10), ('etf',1)]:
        scope = published['scopes'][name]
        assert scope['instruments'] == count
        assert scope['matched_fields'] == len(rows)*count*5
        assert set(scope['rejected']) == {'missing_session','missing_report','changed_isin',
                                          'late_receipt','one_paise_revision'}
    with pytest.raises(ValueError, match='recent source directory'):
        build_windows(STORE, None, portfolio='etf')


def test_warmup_receipts_and_rank_replay():
    from warmup import CALENDARS, verify_receipts, digest
    pinned = json.loads((HERE / 'warmup-receipts.json').read_bytes())
    result = json.loads((HERE / 'warmup-result.json').read_bytes())
    assert result['warmup_receipts_sha256'] == digest(pinned)
    days = sorted(date.fromisoformat(k[6:]) for k in pinned if k.startswith('close-'))
    assert len(days) == 65 and days[0] == date(2026,6,1) and days[-1] == date(2026,8,31)
    routes = daily_sources([{'date': d} for d in days])
    routes = {k:v for k,v in routes.items() if not k.startswith('derivatives-')}
    routes.update(CALENDARS)
    assert routes.keys() == pinned.keys()
    assert all(row['url'] in routes[k] for k,row in pinned.items())
    assert result['matched_fields'] == result['sessions'] * 11 * 5 == 7425
    assert result['replay']['forward_observations'] == 0
    key = 'press-2026-06-01'
    for field, value in [('url','https://example.org'), ('size',1), ('sha256','0'*64)]:
        with pytest.raises(ValueError, match='differs from pinned'):
            verify_receipts({**pinned, key: {**pinned[key], field:value}}, pinned)
    with pytest.raises(ValueError, match='coverage'):
        verify_receipts({k:v for k,v in pinned.items() if k != key}, pinned)
    verify_receipts({**pinned,key:{**pinned[key],'captured_utc':'2026-12-14T10:00:00Z'}}, pinned)


def test_extended_release_preserves_original_and_adds_only_scheduled_dates():
    original = json.loads((HERE / "result.json").read_bytes())
    release = json.loads((HERE / "result-2026-12-11.json").read_bytes())
    assert original["last_session"] == str(LAST_SESSION)
    assert release["last_session"] == str(EXTENDED_SESSION)
    assert release["observed_sessions"] == len(release["sessions"]) == 70
    assert release["matching_exchange_fields"] == release["exchange_bars"]*5 == 3850
    assert [s["number"] for s in release["sessions"]] == list(range(2026234,2026164,-1))
    assert all(s["schedule_url"] == release["sources"][s["source"]] for s in release["sessions"])
    later = [{"date":date.fromisoformat(s["date"])} for s in reversed(release["sessions"])
             if s["date"] > original["last_session"]]
    assert daily_sources(later) == {}
    routes = daily_sources(later, EXTENDED_SESSION)
    assert len(routes) == 12 and routes.keys() == release["extension_receipts"].keys()
    for key, receipt in release["extension_receipts"].items():
        assert receipt["url"] in routes[key]
    assert release["corporate_actions"] == original["corporate_actions"]


def test_extension_reacquisition_cannot_rewrite_pinned_evidence():
    release = json.loads((HERE / "result-2026-12-11.json").read_bytes())
    sessions = [{"date":date.fromisoformat(s["date"])} for s in reversed(release["sessions"])]
    fresh = release["extension_receipts"]
    key = "close-2026-12-11"
    fresh[key]["captured_utc"] = "2026-12-13T00:00:00Z"
    verify_extension(fresh, sessions, {}, EXTENDED_SESSION)
    for values in ({"sha256":"0"*64}, {"size":0}, {"url":"https://example.org/report"}):
        with pytest.raises(ValueError, match="differs from pinned"):
            verify_extension({**fresh,key:{**fresh[key],**values}}, sessions, {}, EXTENDED_SESSION)
    with pytest.raises(ValueError, match="overlapping"):
        verify_extension(fresh, sessions, {key:fresh[key]}, EXTENDED_SESSION)
    del fresh[key]
    with pytest.raises(ValueError, match="Incomplete"):
        verify_extension(fresh, sessions, {}, EXTENDED_SESSION)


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
    extra = dict(date=EXTENDED_SESSION,settlement=date(2026,12,14))
    extended = check_paper_reference(Reference(**fields), [*scheduled,extra], ids, events, EXTENDED_SESSION)
    assert extended["last_session"] == "2026-12-11"
    assert any("exclude non-trading" in e for e in extended["errors"])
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
