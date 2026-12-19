from datetime import datetime, timedelta, timezone
import json

import pytest

from scripts import fyers_daily_feed as fyers


NOW = datetime(2020,10,6,12,tzinfo=timezone.utc)


def reference():
    return dict(instruments={"ABC.NS":"IN0000000001","XYZ.NS":"IN0000000002"},price_basis="raw",
        raw_price_source="Raw units verified in fixture",actions_source="Complete fixture action file",
        calendar_source="Fixture NSE sessions",settlement_source="Fixture settlement schedule",
        calendar_version="fixture-v1",rules_version="fixture-v1",actions_complete_through="2020-10-07T12:00Z",
        sessions=[dict(date=f"2020-10-{d:02}",open=f"2020-10-{d:02}T03:45Z",close=f"2020-10-{d:02}T10:00Z",
                       settlement="2020-10-12T11:00Z") for d in (5,6,7)])


class FixtureClient:
    def __init__(self):
        self.calls = []

    def candles(self, symbol, start, end):
        self.calls.append((symbol,start,end))
        return [[int(datetime.fromisoformat("2020-10-"+d+"T00:00:00+05:30").timestamp()),100,104,98,102,4000]
                for d in ("05","06") if start <= "2020-10-"+d <= end]


def test_multiyear_feed_and_research_archive_preserve_overlapping_candles(tmp_path):
    from data.fyers_archive import HistoryReference, capture
    from evidence.storage import Store

    start = datetime(2021, 1, 4, tzinfo=timezone.utc)
    # Explicit fixture sessions over two years, with the final two dates reserved for the restart.
    dates = [(start + timedelta(days=i)).date() for i in range(570) if i % 7 < 5]
    sessions = [dict(date=day.isoformat(), open=f"{day}T03:45Z", close=f"{day}T10:00Z",
                     settlement=f"{day + timedelta(days=2)}T11:00Z") for day in dates]
    raw = {str(day): [int(datetime.fromisoformat(f"{day}T00:00:00+05:30").timestamp()),100,104,98,102,4000]
           for day in dates}
    now = datetime.fromisoformat(f"{dates[-3]}T12:00:00+00:00")
    next_close = datetime.fromisoformat(f"{dates[-2]}T12:00:00+00:00")
    ref = fyers.Reference(**{**reference(), "sessions":sessions, "actions_complete_through":f"{dates[-1]}T12:00Z"})
    class Client:
        def __init__(self):
            self.calls = []
            self.revise_overlap = False
        def candles(self, symbol, first, last):
            rows = [row.copy() for day,row in raw.items() if first <= day <= last]
            if self.revise_overlap and self.calls and self.calls[-1][-1] == first:
                rows[0][4] += 1
            self.calls.append((symbol,first,last))
            return rows

    client = Client()
    path = tmp_path/"reference.json"
    path.write_text(ref.model_dump_json())
    output = tmp_path/"fyers-IN-1d.json"
    assert fyers.publish(path,tmp_path,client,clock=lambda:now) == (len(dates)-2)*2
    original = fyers.Feed.model_validate_json(output.read_bytes())
    assert client.calls[0][2] == client.calls[1][1] == str(dates[199])
    assert client.calls[1][2] == client.calls[2][1] == str(dates[398])
    client.calls.clear()
    assert fyers.publish(path,tmp_path,client,clock=lambda:next_close) == (len(dates)-1)*2
    updated = fyers.Feed.model_validate_json(output.read_bytes())
    assert client.calls == [(symbol, str(dates[-3]), str(dates[-2])) for symbol in ref.instruments]
    old_rows = [bar for bar in updated.bars if bar.session != str(dates[-2])]
    assert old_rows == original.bars
    assert all(fyers.utc(bar.received_at) == next_close for bar in updated.bars if bar.session == str(dates[-2]))
    # A market session omitted precisely at a batch boundary must still appear in the overlapped response.
    bad_ref = ref.model_copy(update={"sessions": [s for i,s in enumerate(ref.sessions) if i != 200]})
    with pytest.raises(ValueError, match="Off-calendar"):
        fyers.build_feed(bad_ref, Client(), None, lambda: now)
    client = Client()
    client.revise_overlap = True
    with pytest.raises(ValueError, match="revised"):
        fyers.build_feed(ref, client, None, lambda: now)

    history = HistoryReference(instruments=ref.instruments,sessions=dates[:-2],calendar_source="Synthetic dates",
        instrument_source="Fixture symbols",selection_note="Fixed synthetic equities",adjustment_note="Unadjusted fixture prices")
    store = Store(tmp_path/"research")
    saved = store.get(capture(history, Client(), store, lambda:next_close),"fyers_history")
    assert all(rows == [raw[str(day)] for day in dates[:-2]] for rows in saved["candles"].values())
    client = Client()
    client.revise_overlap = True
    with pytest.raises(ValueError, match="revised"):
        capture(history, client, store, lambda:next_close)


def test_receipts_restart_and_malformed_inputs(tmp_path):
    ref = fyers.Reference(**reference())
    client = FixtureClient()
    original = fyers.build_feed(ref,client,None,lambda:NOW)
    assert len(original.bars) == 4 and len(client.calls) == 2
    restarted = fyers.build_feed(ref,client,original,lambda:NOW+timedelta(minutes=2))
    assert restarted.bars == original.bars and len(client.calls) == 3
    assert restarted.generated_at != original.generated_at
    path = tmp_path/"reference.json"
    path.write_text(json.dumps(reference()))
    # Persist the externally supplied reference and earlier envelope. A failed update cannot replace it.
    target = tmp_path/"fyers-IN-1d.json"
    target.write_text(original.model_dump_json(),encoding="utf-8")
    before = target.read_bytes()
    with pytest.raises(ValueError,match="coverage has expired"):
        fyers.publish(path,tmp_path,client)
    assert target.read_bytes() == before


@pytest.mark.parametrize("bad",["duplicate","out of order","revised","missing","bad OHLC"])
def test_rejects_bad_provider_data(bad):
    client = FixtureClient()
    ref = fyers.Reference(**reference())
    original = fyers.build_feed(ref,client,None,lambda:NOW)
    candles = client.candles
    def broken(symbol,start,end):
        rows = candles(symbol,start,end)
        if bad == "duplicate":
            rows += rows[:1]
        elif bad == "out of order":
            rows.reverse()
        elif bad == "missing":
            rows.pop()
        else:
            rows[-1][4] = 101 if bad == "revised" else 10000
        return rows
    client.candles = broken
    with pytest.raises(ValueError):
        fyers.build_feed(ref,client,original if bad=="revised" else None,lambda:NOW)


def test_auth_and_provider_error_redaction(monkeypatch):
    monkeypatch.setattr(fyers, "require_research_rights", lambda: None)  # isolated mock transport below
    monkeypatch.delenv("FYERS_APP_ID",raising=False)
    with pytest.raises(ValueError,match="Configure"):
        fyers.HistoryClient()
    monkeypatch.setenv("FYERS_APP_ID","test-app")
    monkeypatch.setenv("FYERS_ACCESS_TOKEN","test-secret")
    class Rejected:
        status_code = 401
        def __enter__(self): return self
        def __exit__(self,*args): pass
    def get(url, **kwargs):
        assert url == "https://api-t1.fyers.in/data/history" and kwargs["allow_redirects"] is False
        assert kwargs["params"]["symbol"] == "NSE:ABC-EQ"
        assert kwargs["headers"]["Authorization"] == "test-app:test-secret"
        return Rejected()
    monkeypatch.setattr(fyers.requests,"get",get)
    with pytest.raises(ValueError,match="HTTP 401") as err:
        fyers.HistoryClient().candles("ABC.NS","2020-10-05","2020-10-06")
    assert "test-secret" not in str(err.value)


@pytest.mark.parametrize("change,reason",[
    ({"instruments":{"ABC.NS":"IN0000000001","XYZ.NS":"IN0000000001"}},"Duplicate"),
    ({"instruments":{"ABC":"IN0000000001"}},"ISIN"),
    ({"actions":[dict(id="split",symbol="OTHER.NS",kind="split",amount=2,effective_at=NOW.isoformat())]},"unknown instrument"),
    ({"sessions":[{**reference()["sessions"][0],"date":"2020-10-04"},reference()["sessions"][1]]},"opening date"),
])
def test_reference_rejects_ambiguous_instrument_or_session(change,reason):
    with pytest.raises(ValueError,match=reason):
        fyers.Reference(**{**reference(),**change})


def test_restart_rejects_first_receipt_rewrites():
    ref=reference()
    ref["actions"]=[dict(id="split",symbol="ABC.NS",kind="split",amount=2,effective_at="2020-10-06T03:45Z")]
    first=fyers.build_feed(fyers.Reference(**ref),FixtureClient(),None,lambda:NOW)
    edited_session={**ref["sessions"][0],"settlement":"2020-10-13T11:00Z"}
    for changed,reason in [
        ({"rules_version":"reviewed-v2"},"identity"),
        ({"sessions":[edited_session,*ref["sessions"][1:]]},"session was revised"),
        ({"sessions":ref["sessions"][1:]},"omits previously published"),
        ({"actions":[]},"withdrawn or revised"),
    ]:
        with pytest.raises(ValueError,match=reason):
            fyers.build_feed(fyers.Reference(**{**ref,**changed}),FixtureClient(),first,lambda:NOW)


def test_bonus_credit_cannot_rewrite_a_published_feed_or_missed_open(tmp_path):
    ref = reference()
    grant = dict(id='grant', symbol='ABC.NS', kind='bonus', amount=1, effective_at='2020-10-05T03:45Z')
    release = dict(id='credit', symbol='ABC.NS', kind='bonus_release', amount=1, bonus_id='grant',
                   account_ref='a'*32+':0', receipt='fixture-1', received_at='2020-10-05T11:00Z',
                   credited_units=17, effective_at='2020-10-06T03:45Z')
    path = tmp_path / 'reference.json'
    target = tmp_path / 'fyers-IN-1d.json'
    def publish(at, actions):
        path.write_text(json.dumps(dict(ref, actions=actions)))
        fyers.publish(path, tmp_path, FixtureClient(), clock=lambda:at)
    publish(NOW-timedelta(days=1), [grant])
    original = target.read_bytes()
    with pytest.raises(ValueError, match='backdate'):
        publish(NOW, [grant, release])
    assert target.read_bytes() == original
    publish(NOW, [grant])
    original = target.read_bytes()
    with pytest.raises(ValueError, match='backdate'):
        publish(NOW+timedelta(minutes=1), [grant, dict(release, effective_at=NOW.isoformat())])
    assert target.read_bytes() == original
    release['effective_at'] = '2020-10-06T12:01Z'
    publish(NOW+timedelta(minutes=1), [grant, release])
    publish(NOW+timedelta(minutes=2), [grant, release])
    original = target.read_bytes()
    with pytest.raises(ValueError, match='withdrawn or revised'):
        publish(NOW+timedelta(minutes=3), [grant, dict(release, credited_units=18)])
    assert target.read_bytes() == original


def test_restart_preserves_previously_announced_next_session(tmp_path):
    ref = reference()
    path = tmp_path / "reference.json"
    path.write_text(json.dumps(ref))
    client = FixtureClient()
    fyers.publish(path, tmp_path, client, clock=lambda:NOW)
    target = tmp_path / "fyers-IN-1d.json"
    previous = target.read_bytes()
    original_next = ref["sessions"][-1]
    ref["sessions"][-1] = {k: v.replace("2020-10-07", "2020-10-08") for k, v in original_next.items()}
    path.write_text(json.dumps(ref))
    client.calls.clear()
    with pytest.raises(ValueError, match="session was withdrawn"):
        fyers.publish(path, tmp_path, client, clock=lambda:NOW)
    assert target.read_bytes() == previous and client.calls == []
    ref["sessions"].insert(-1, original_next)
    path.write_text(json.dumps(ref))
    assert fyers.publish(path, tmp_path, client, clock=lambda:NOW) == 4


@pytest.mark.parametrize("symbol,close,other", [
    ("AXISBANK.NS", "15:45", "15:30"), ("NIFTYBEES.NS", "15:30", "15:45")])
def test_separate_closes_preserve_previous_publication(tmp_path, symbol, close, other):
    def instant(day, hour):
        return datetime.fromisoformat(f"2026-12-{day}T{hour}:00+05:30")

    days = ["04", "07", "08"]
    sessions = [dict(date=f"2026-12-{day}", open=instant(day, "09:15").isoformat(),
                     close=instant(day, "15:35" if day == "04" and close == "15:45" else close).isoformat(),
                     settlement=instant(payout, "16:00").isoformat())
                for day, payout in zip(days, ["07","08","09"])]
    path = tmp_path / "reference.json"
    ref = dict(reference(), instruments={symbol:"IN0000000001"}, sessions=sessions,
               actions_complete_through=instant("09", "18:00").isoformat())
    path.write_text(json.dumps(ref))
    directory = tmp_path / symbol
    output = directory / "fyers-IN-1d.json"
    client = FixtureClient()
    rows = [[int(instant(day, "00:00").timestamp()),100,104,98,102,4000] for day in days]
    client.candles = lambda *_: rows[:1]
    before = instant("07", close) - timedelta(seconds=1)
    assert fyers.publish(path, directory, client, clock=lambda:before) == 1
    saved = output.read_bytes()
    after = instant("07", close) + timedelta(seconds=1)
    with pytest.raises(ValueError, match="every requested"):
        fyers.publish(path, directory, client, clock=lambda:after)
    assert output.read_bytes() == saved
    for times, message in [
        ([before - timedelta(seconds=1)], "earlier capture"),
        ([before, before, after], "changed during capture"),
    ]:
        clock = iter(times)
        with pytest.raises(ValueError, match=message):
            fyers.publish(path, directory, client, clock=lambda:next(clock))
        assert output.read_bytes() == saved
    client.candles = lambda *_: rows[:2]
    clock = iter([after, after+timedelta(seconds=2), after+timedelta(seconds=1)])
    with pytest.raises(ValueError, match="changed during capture"):
        fyers.publish(path, directory, client, clock=lambda:next(clock))
    assert output.read_bytes() == saved
    assert fyers.publish(path, directory, client, clock=lambda:after) == 2
    updated = fyers.Feed.model_validate_json(output.read_bytes())
    assert updated.bars[0].received_at == fyers.utc(before.isoformat()).isoformat()
    assert fyers.utc(updated.bars[1].end) == instant("07", close)
    sessions[1]["close"] = instant("07", other).isoformat()
    path.write_text(json.dumps(ref))
    saved = output.read_bytes()
    with pytest.raises(ValueError, match="session was revised"):
        fyers.publish(path, directory, client, clock=lambda:after)
    assert output.read_bytes() == saved


def test_readiness_reports_next_open_after_current_time_not_feed_generation(tmp_path):
    from paper.models import Deployment
    from paper.service import PaperService
    generated = datetime.fromisoformat("2020-10-06T03:44:00+00:00")
    feed = fyers.build_feed(fyers.Reference(**reference()), FixtureClient(), None, lambda:generated)
    service = PaperService(tmp_path, lambda cfg:feed, lambda:"2020-10-06T03:46:00+00:00")
    cfg = Deployment(name="Preview", market="IN", currency="INR", provider="fyers",
        universe=["ABC.NS"], strategies=[dict(name="Test", adapter="allocation", reference="fixture",
                                                parameters={"weights":{"ABC.NS":.1}})])
    result = service.readiness(service.create(cfg)["id"])
    assert result["ready"] and result["daily_feed"]["session"] == "2020-10-07"


def test_capture_must_finish_before_the_next_boundary():
    ref=fyers.Reference(**reference())
    with pytest.raises(ValueError,match="completed sessions"):
        fyers.build_feed(ref,FixtureClient(),None,lambda:NOW-timedelta(days=2))
    long_ref=reference()
    long_ref["sessions"].insert(0,dict(date="2019-01-01",open="2019-01-01T03:45Z",close="2019-01-01T10:00Z",
                                      settlement="2019-01-03T11:00Z"))
    with pytest.raises(ValueError,match="366"):
        fyers.build_feed(fyers.Reference(**long_ref),FixtureClient(),None,lambda:NOW)
    with pytest.raises(InterruptedError):
        fyers.build_feed(ref,FixtureClient(),None,lambda:NOW,cancel=lambda:True)
    times=iter([NOW,NOW,NOW,NOW+timedelta(days=1)])
    with pytest.raises(ValueError,match="changed during capture"):
        fyers.build_feed(ref,FixtureClient(),None,lambda:next(times))
    client=FixtureClient()
    client.candles=lambda *_:[[1,"100",101,98,100,1000]]
    with pytest.raises(ValueError,match="Invalid FYERS daily candle"):
        fyers.build_feed(ref,client,None,lambda:NOW)


def test_bounded_transport_and_sanitized_failure(monkeypatch):
    monkeypatch.setattr(fyers, "require_research_rights", lambda: None)
    monkeypatch.setenv("FYERS_APP_ID","fixture")
    monkeypatch.setenv("FYERS_ACCESS_TOKEN","private-fixture")
    class Response:
        status_code=200
        def __init__(self,data): self.data=data
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def iter_content(self,_size): yield self.data
    for data,reason in [(b'{"s":"ok","candles":[]}',None),(b'{"s":"error","secret":"private-fixture"}',"rejected"),
                        (b'\xffprivate-fixture',"invalid JSON"),
                        (b" "*500001,"batch size")]:
        monkeypatch.setattr(fyers.requests,"get",lambda *args,**kwargs:Response(data))
        fetch=fyers.HistoryClient().candles
        if reason:
            with pytest.raises(ValueError,match=reason) as err:
                fetch("ABC.NS","2020-10-05","2020-10-06")
            assert "private-fixture" not in str(err.value)
        else:
            assert fetch("ABC.NS","2020-10-05","2020-10-06")==[]
    def timeout(*args,**kwargs):
        raise fyers.requests.Timeout("private-fixture")
    monkeypatch.setattr(fyers.requests,"get",timeout)
    with pytest.raises(ValueError,match="transport unavailable") as err:
        fyers.HistoryClient().candles("ABC.NS","2020-10-05","2020-10-06")
    assert "private-fixture" not in str(err.value)


def test_cli_reports_failures_without_echoing_invalid_private_configuration(tmp_path,monkeypatch):
    import os
    import subprocess
    import sys
    path=tmp_path/"history.json"
    path.write_text(json.dumps({"secrets":"must-not-appear-in-output"}),encoding="utf-8")
    args=["scripts.fyers_daily_feed","--reference",str(path),"--capture-history"]
    output=subprocess.run([sys.executable,"-m",*args],capture_output=True,text=True,timeout=20,
                          env={**os.environ,"FYERS_APP_ID":"test-app","FYERS_ACCESS_TOKEN":"test-token"})
    assert output.returncode and "Invalid FYERS reference" in output.stderr
    assert "must-not-appear" not in output.stderr and "test-token" not in output.stderr
    monkeypatch.setattr(fyers,"HistoryClient",FixtureClient)
    monkeypatch.setattr(fyers.sys,"argv",[*args,"--watch"])
    with pytest.raises(ValueError,match="runs once"):
        fyers.main()


def test_publisher_cli_atomic_failure_and_watch_retry(tmp_path,monkeypatch,capsys):
    import sys
    path=tmp_path/"paper.json"
    monkeypatch.setattr(fyers,"HistoryClient",FixtureClient)
    argv=["publisher","--reference",str(path),"--directory",str(tmp_path)]
    monkeypatch.setattr(sys,"argv",argv)
    def unavailable(*_,nse_source_directory=None):
        raise ValueError("FYERS history transport unavailable")
    monkeypatch.setattr(fyers,"publish",unavailable)
    assert fyers.main()==1
    assert "FYERS history transport unavailable" in capsys.readouterr().err
    calls=[]
    def once_then_success(*_,nse_source_directory=None):
        calls.append(1)
        if len(calls)==1:
            raise OSError("sensitive file path")
        return 4
    monkeypatch.setattr(fyers,"publish",once_then_success)
    monkeypatch.setattr(sys,"argv",[*argv,"--watch"])
    def after_retry(seconds):
        assert seconds==180
        if len(calls)==2: raise KeyboardInterrupt()
    monkeypatch.setattr(fyers.time,"sleep",after_retry)
    with pytest.raises(KeyboardInterrupt):
        fyers.main()
    log=capsys.readouterr()
    assert "Published 4" in log.out and "Publication failed" in log.err and "sensitive" not in log.err
    monkeypatch.setattr(sys,"argv",argv)
    assert fyers.main()==0


def test_archived_history_joins_shared_research_and_rejects_missing_days(tmp_path, monkeypatch):
    monkeypatch.setattr("data.fyers_policy.require_research_rights", lambda: None)  # artificial store
    from data.fyers_archive import HistoryReference,capture,load_archive
    from evidence.storage import Store
    days = [(NOW-timedelta(days=i)).date() for i in range(43,1,-1) if (NOW-timedelta(days=i)).weekday()<5]
    config = HistoryReference(sessions=days,instruments=reference()["instruments"],
        calendar_source="Artificial NSE calendar fixture",instrument_source="Test mapping",selection_note="Synthetic research sample",
        adjustment_note="Artificial prices without actions")
    data = [[int(datetime.combine(d,NOW.time(),timezone.utc).timestamp()),100,104,98,102,4000] for d in days]
    class Client:
        def candles(self,*args): return data
    store=Store(tmp_path)
    key=capture(config,Client(),store,lambda:NOW)
    loaded=load_archive(["ABC.NS"],"XYZ.NS","2y",key,store)
    assert len(loaded.benchmark)==len(days) and loaded.metadata["archive_id"]==key
    assert loaded.metadata["currency"]=="INR" and list(loaded.ohlcv)==["ABC.NS"]
    data.pop(4)
    with pytest.raises(ValueError,match="calendar"):
        capture(config,Client(),store,lambda:NOW)
    assert len(load_archive(["ABC.NS"],"XYZ.NS","2y",key,store).benchmark)==len(days)
    with pytest.raises(ValueError,match="absent"):
        load_archive(["MISSING.NS"],"XYZ.NS","2y",key,store)
    original=store.get(key,"fyers_history")
    original["candles"]["XYZ.NS"].pop(0)
    altered=store.put("fyers_history",original)
    with pytest.raises(ValueError,match="differ"):
        load_archive(["ABC.NS"],"XYZ.NS","2y",altered,store)
    for mutate,reason in [({"sessions":list(reversed(days))},"increasing"),
        ({"instruments":{"ABC.NS":"IN0000000001","XYZ.NS":"IN0000000001"}},"Duplicate"),
        ({"instruments":{"ABC":"IN0000000001"}},"ISIN")]:
        with pytest.raises(ValueError,match=reason):
            HistoryReference.model_validate({**config.model_dump(),**mutate})
    with pytest.raises(ValueError,match="before today"):
        capture(config,Client(),store,lambda:NOW-timedelta(days=5))
    long_window=config.model_copy(update={"sessions":[days[0]-timedelta(days=500),*days]})
    with pytest.raises(ValueError,match="excessive"):
        capture(long_window,Client(),store,lambda:NOW)
    data[0][2]=0
    with pytest.raises(ValueError,match="OHLCV"):
        capture(config,Client(),store,lambda:NOW)
    data[0][2]=float("nan")
    with pytest.raises(ValueError):
        capture(config,Client(),store,lambda:NOW)
    data[0][2]="unavailable"
    with pytest.raises(ValueError,match="Malformed"):
        capture(config,Client(),store,lambda:NOW)


def test_published_envelope_drives_frozen_momentum_and_replays_next_open(tmp_path, monkeypatch):
    monkeypatch.setattr("data.fyers_policy.require_research_rights", lambda: None)  # artificial store
    """All ten symbols, sessions and prices are invented. No vendor or broker is contacted."""
    import math
    from data.fyers_archive import HistoryReference, capture, load_archive
    from evidence.storage import Store
    from paper.models import Deployment
    from paper.service import PaperService
    from research.workspace import ResearchRequest

    # Reserve the final three artificial sessions for a signal, its execution and the next eligible open.
    days = [(NOW + timedelta(days=i)).date() for i in range(183) if (NOW + timedelta(days=i)).weekday() < 5]
    instruments = {f"TEST{i}.NS": f"IN{i:010}" for i in range(10)}
    sessions = [dict(date=str(d), open=f"{d}T03:45Z", close=f"{d}T10:00Z",
                     settlement=f"{d+timedelta(days=3)}T11:00Z") for d in days]
    rows = {}
    for i, symbol in enumerate(instruments):
        candles = {}
        for j, day in enumerate(days):
            opening = 100 + i + 0.18*j + math.sin(j*(i+1)/10)
            close = opening + 0.4
            timestamp = int(datetime.fromisoformat(f"{day}T00:00:00+05:30").timestamp())
            candles[str(day)] = [timestamp, opening, close+1, opening-1, close, 100_000]
        rows[symbol] = candles

    class DailyClient:
        def candles(self, symbol, start, end):
            return [values for day, values in rows[symbol].items() if start <= day <= end]

    client = DailyClient()
    def after_close(day):
        return datetime.fromisoformat(f"{day}T10:02:00+00:00")

    current = after_close(days[-4])
    archive = Store(tmp_path/"research")
    history = HistoryReference(instruments=instruments, sessions=days[:-4],
        calendar_source="Artificial sessions", instrument_source="Fixture symbol mapping",
        selection_note="Ten synthetic test securities", adjustment_note="Artificial raw series without actions")
    archive_id = capture(history, client, archive, lambda: current)
    names = list(instruments)
    bundle = load_archive(names, names[0], "2y", archive_id, archive)
    assert list(bundle.ohlcv) == names and bundle.metadata["archive_id"] == archive_id
    mandate = ResearchRequest(name="Fixture momentum", hypothesis="Test ten artificial trending securities",
        data_mode="fyers", fyers_archive_id=archive_id, symbols=names, benchmark=names[0],
        sleeves=[dict(strategy="time_series_momentum", budget=100, lookback=21)],
        regime_enabled=False, initial_capital=100_000, rebalance="daily", portfolio_method="inverse_volatility")
    cfg = Deployment(name=mandate.name, market="IN", currency="INR", provider="fyers", universe=names,
        capital=mandate.initial_capital, max_asset_weight=mandate.max_asset_weight,
        commission_bps=mandate.commission_bps, slippage_bps=mandate.slippage_bps,
        strategies=[dict(name=mandate.name, adapter="research", reference="fixture", parameters=mandate.model_dump())])

    descriptor = tmp_path/"reference.json"
    descriptor.write_text(json.dumps({**reference(), "sessions":sessions, "instruments":instruments,
        "actions_complete_through":sessions[-1]["close"]}), encoding="utf-8")
    directory = tmp_path/"feed"
    def refresh():
        return fyers.publish(descriptor, directory, client, clock=lambda: current)
    def load_feed(_cfg):
        return json.loads((directory/"fyers-IN-1d.json").read_bytes())
    def start_account():
        return PaperService(tmp_path/"paper", load_feed, lambda: current.isoformat())

    refresh()
    service = start_account()
    key = service.create(cfg, {"fixture":mandate.model_dump()})["id"]
    assert service.readiness(key)["ready"]
    service.control(key, "activate")
    service.process(key)
    assert service.get(key)["last_decision"] is None
    current = after_close(days[-3])
    refresh()
    service.process(key)
    decided = service.get(key)
    assert decided["status"] == "active" and decided["last_decision"] == current.isoformat()
    assert decided["accounts"]["0"]["orders"] and not decided["accounts"]["0"]["fills"]
    feed_file = directory / "fyers-IN-1d.json"
    latest = load_feed(cfg)
    assert decided["feed_generated_at"] == latest["generated_at"]
    feed_file.write_text(json.dumps(dict(latest, generated_at=(current-timedelta(seconds=1)).isoformat())))
    with pytest.raises(ValueError, match="moved backwards"):
        start_account().process(key)
    assert service.get(key) == decided
    feed_file.write_text(json.dumps(latest))
    first_decision = current
    current = after_close(days[-2])
    refresh()
    service = start_account()
    service.process(key)
    account = service.get(key)["accounts"]["0"]
    fills = account["fills"]
    assert fills and all(fill["decision_at"] == first_decision.isoformat() for fill in fills)
    expected_cash = cfg.capital
    for fill in fills:
        candle = rows[fill["symbol"]][str(days[-2])]
        assert fill["side"] == "BUY" and fill["quantity"] > 0 and type(fill["quantity"]) is int
        assert fyers.utc(fill["market_at"]) == fyers.utc(sessions[-2]["open"])
        assert fill["price"] == pytest.approx(candle[1]*(1 + cfg.slippage_bps/10_000))
        cost = fill["quantity"]*fill["price"]
        expected_cash -= cost*(1 + cfg.commission_bps/10_000)
    assert account["cash"] == pytest.approx(expected_cash) and expected_cash >= 0
    market_value = sum(p["quantity"]*rows[s][str(days[-2])][4] for s,p in account["positions"].items())
    assert account["nav"] == pytest.approx(expected_cash + market_value)
    service.process(key)
    exported = service.ledger.export(key)
    assert exported["state"]["accounts"]["0"] == account and exported["broker_verified"] is False
    assert exported["config"]["spec"]["strategies"][0]["parameters"]["fyers_archive_id"] == archive_id
