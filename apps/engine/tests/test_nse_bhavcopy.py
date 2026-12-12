from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from data.nse_bhavcopy import (DATED_FORMAT, PORTFOLIO_FORMAT, FIELDS, cash_report, compare_archive,
                               compare_pinned_archive, verify_paper_baseline)
from evidence.storage import atomic_json, digest
from scripts import fyers_daily_feed as fyers


DAY = date(2026, 12, 7)
IDS = {"EXAMPLE.NS": "INE000000001"}
HEADER = "TradDt,BizDt,Sgmt,Src,SsnId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,LastPric,FinInstrmId"
ROW = "2026-12-07,2026-12-07,CM,NSE,F1,INE000000001,EXAMPLE,EQ,10,12,9,11.10,27,11.05,400"


def report(rows=(ROW,), day=DAY):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv", "\n".join([HEADER, *rows]))
    return stream.getvalue()


def test_compares_official_close_even_when_last_trade_differs():
    expected = {str(DAY): cash_report(report(), DAY, IDS)}
    values, last, token = expected[str(DAY)]["EXAMPLE.NS"]
    assert values == tuple(map(Decimal, ["10", "12", "9", "11.10", "27"]))
    assert last == Decimal("11.05") and token == "400"
    stamp = int(datetime.fromisoformat("2026-12-07T00:00:00+05:30").timestamp())
    candle = [stamp, 10, 12, 9, 11.10, 27]
    sample = dict(reference=dict(instruments=IDS, sessions=[str(DAY)]), candles={"EXAMPLE.NS": [candle]})
    assert compare_archive(sample, IDS, expected) == dict(fields_compared=5, mismatch_count=0, mismatches=[])
    for i, field in enumerate(FIELDS, 1):
        original = candle[i]
        candle[i] = 11.05 if i == 4 else original + 1
        result = compare_archive(sample, IDS, expected)
        assert result["mismatch_count"] == 1 and result["mismatches"][0]["field"] == field
        candle[i] = original
    candle[0] -= 86400
    with pytest.raises(ValueError, match="candle date"):
        compare_archive(sample, IDS, expected)
    sample["candles"]["EXAMPLE.NS"] = []
    with pytest.raises(ValueError, match="Incomplete"):
        compare_archive(sample, IDS, expected)
    sample["reference"]["sessions"] = []
    with pytest.raises(ValueError, match="different instruments or sessions"):
        compare_archive(sample, IDS, expected)


@pytest.mark.parametrize("rows,reason", [
    ([], "Missing"), ([ROW, ROW], "Duplicate"), ([ROW.replace("EQ", "BE")], "Missing"),
    ([ROW.replace("INE000000001", "INE000000002")], "identity"), ([ROW.replace("F1", "F2")], "identity"),
    ([ROW.replace("27,", "27.1,")], "OHLCV"), ([ROW.replace(",9,", ",15,")], "OHLCV"),
    ([ROW.replace("11.10", "NaN")], "OHLCV")])
def test_rejects_ambiguous_or_invalid_records(rows, reason):
    with pytest.raises(ValueError, match=reason):
        cash_report(report(rows), DAY, IDS)


def test_rejects_file_for_wrong_date():
    with pytest.raises(ValueError, match="member"):
        cash_report(report(day=date(2026, 12, 4)), DAY, IDS)


def test_portfolio_baseline_tracks_two_changes_and_an_unchanged_security(tmp_path):
    from types import SimpleNamespace
    from copy import deepcopy
    old, middle, final, stable = [f"INE00000000{i}" for i in range(1,5)]
    names = {"EXAMPLE.NS":final, "STABLE.NS":stable}
    days = [f"2026-12-{d:02}" for d in range(7,11)]
    at = datetime(2026,12,10,14,tzinfo=timezone.utc)
    sessions, sources, events, bars, actions = {}, {}, [], [], []
    def save(key, raw):
        (tmp_path/digest(raw)).write_bytes(raw)
        sources[key] = dict(sha256=digest(raw),captured_utc=at.isoformat())
    for day, isin in zip(days,[old,old,middle,final],strict=True):
        sessions[day] = SimpleNamespace(open=day+"T03:45Z")
        first = ROW.replace(str(DAY),day).replace(old,isin)
        second = first.replace(isin,stable).replace("EXAMPLE","STABLE").replace(",400",",401")
        save(day,report([first,second],date.fromisoformat(day)))
        bars.extend(SimpleNamespace(session=day,symbol=s,open=10,high=12,low=9,close=11.1,volume=27) for s in names)
    for previous, current, ex, switch in [(old,middle,days[1],days[2]),(middle,final,days[3],days[3])]:
        for name in ("listing","adjustment"):
            save(name+ex,(name+ex).encode())
        events.append(dict(symbol="EXAMPLE",old_isin=previous,new_isin=current,trade_ex_date=ex,
                           first_new_file_date=switch,listing_date="2026-12-04",listing="listing"+ex,
                           adjustment="adjustment"+ex,split_multiple=2,bonus_per_post_split_share=1,combined_multiple=4))
        actions.extend(fyers.Action(id=k+ex,kind=k,amount=n,symbol="EXAMPLE.NS",effective_at=sessions[ex].open)
                       for k,n in [("bonus",1),("split",2)])
    manifest = dict(format=PORTFOLIO_FORMAT, formation={**names,"EXAMPLE.NS":old},
                    audit=dict(events=events[::-1],sources=sources),legacy_sessions=[],
                    reports={d:sources[d]["sha256"] for d in days})
    def check(record, supplied=actions):
        key = digest(record)
        atomic_json(tmp_path/key,record)
        verify_paper_baseline(tmp_path,key,names,sessions,bars,at=at,actions=supplied)
        return key
    key = check(manifest)
    sample = dict(reference=dict(instruments=names,sessions=days),
                  candles={s:[[int(datetime.fromisoformat(d+"T00:00+05:30").timestamp()),10,12,9,11.1,27]
                              for d in days] for s in names})
    result = compare_pinned_archive(tmp_path,key,sample,at)
    rows = result["identities"]
    assert result["fields_compared"] == 40 and result["mismatch_count"] == 0
    assert [rows[d]["EXAMPLE.NS"]["trade_isin"] for d in days] == [None,middle,middle,final]
    assert {rows[d]["EXAMPLE.NS"]["security_id"] for d in days} == {"NSE:EQ:"+old}
    assert rows[days[1]]["EXAMPLE.NS"]["discrepancy"] is True
    assert all(rows[d]["STABLE.NS"]["trade_isin"] is None for d in days)
    for supplied in [actions[:-1], actions+[actions[0].model_copy(update={"symbol":"STABLE.NS"})]]:
        with pytest.raises(ValueError,match="exactly once"):
            check(manifest,supplied)
    for change,reason in [({"old_isin":old},"chain"),({"new_isin":stable},"chain"),
                          ({"listing":events[0]["listing"]},"reused"),({"combined_multiple":8},"ratio")]:
        bad = deepcopy(manifest)
        bad["audit"]["events"][0].update(change)
        with pytest.raises(ValueError,match=reason):
            check(bad)
    with pytest.raises(ValueError,match="ending identifier"):
        check(dict(manifest,formation={**manifest["formation"],"STABLE.NS":"INE000000005"}))


def test_dated_baseline_across_split_and_lagging_file(tmp_path):
    old, new = "INE000000002", IDS["EXAMPLE.NS"]
    days = ["2026-12-04","2026-12-07","2026-12-08"]
    at = datetime(2026,12,8,13,tzinfo=timezone.utc)
    sources, checks, candles = {}, [], []
    def save(name, raw, captured):
        (tmp_path / digest(raw)).write_bytes(raw)
        sources[name] = dict(sha256=digest(raw), captured_utc=captured)
    for name in ("listing","adjustment"):
        save(name, name.encode(), "2026-12-03T11:00Z")
    for i, day in enumerate(days):
        isin = new if i==2 else old
        trade = new if i else old
        checks.append(dict(session=day, reported_isin=isin, trade_isin=trade, discrepancy=isin!=trade))
        factor = 1 if i else 10
        stream = BytesIO()
        with ZipFile(stream,"w") as archive:
            archive.writestr(f"cm{day[-2:]}DEC2026bhav.csv",
                "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,TOTTRDQTY,TIMESTAMP,ISIN\n"
                f"EXAMPLE,EQ,{10*factor},{12*factor},{9*factor},{11*factor},10,27,{day[-2:]}-DEC-2026,{isin}\n")
        save(day,stream.getvalue(),day+"T12:00Z")
        stamp = int(datetime.fromisoformat(day+"T00:00:00+05:30").timestamp())
        candles.append([stamp,10*factor,12*factor,9*factor,11*factor,27])
    event = dict(symbol="EXAMPLE", listing="listing", adjustment="adjustment", listing_date="2026-12-03",
                 trade_ex_date=days[1], first_new_file_date=days[2], checks=checks, split_multiple=5,
                 bonus_per_post_split_share=1, combined_multiple=10)
    manifest = dict(format=DATED_FORMAT, reports={d:sources[d]["sha256"] for d in days},
                    legacy_sessions=days, formation={"EXAMPLE.NS":old}, audit=dict(events=[event],sources=sources),
                    changes={"EXAMPLE.NS":dict(formation=old,current=new)})
    key = digest(manifest)
    atomic_json(tmp_path / key, manifest)
    sample = dict(reference=dict(instruments=IDS, sessions=days), candles={"EXAMPLE.NS":candles})
    with pytest.raises(ValueError, match="unavailable"):
        compare_pinned_archive(tmp_path,key,sample,datetime(2026,12,8,11,tzinfo=timezone.utc))
    result = compare_pinned_archive(tmp_path,key,sample,at)
    assert result["fields_compared"] == 15 and not result["mismatches"]
    lag = result["identities"][days[1]]["EXAMPLE.NS"]
    assert (lag["trade_isin"], lag["reported_isin"], lag["discrepancy"]) == (new,old,True)
    wider = dict(reference=dict(instruments={**IDS, "OTHER.NS":"INE000000003"},sessions=[*days,"2026-12-09"]),
                 candles={"EXAMPLE.NS":[*candles, [stamp+86400,10,12,9,11,27]],"OTHER.NS":[[0]*6]*4})
    subset = compare_pinned_archive(tmp_path,key,wider,at,symbols=["EXAMPLE.NS"])
    assert subset["unchecked_sessions"] == 1 and subset["unchecked_symbols"] == ["OTHER.NS"]
    with pytest.raises(ValueError,match="scope differs"):
        compare_pinned_archive(tmp_path,key,wider,at)
    with pytest.raises(ValueError,match="ending trade"):
        compare_pinned_archive(tmp_path,key,dict(sample,reference=dict(instruments={"EXAMPLE.NS":old},sessions=days)),at)
    with pytest.raises(ValueError,match="receipt cutoff"):
        compare_pinned_archive(tmp_path,key,sample,at.replace(tzinfo=None))
    for change, reason in [(dict(legacy_sessions=["2026-12-09"]), "legacy report"),
                           (dict(audit={}), "malformed"), (dict(reports={"20261207":"bad"}),"ISO session")]:
        bad = {**manifest, **change}
        atomic_json(tmp_path/digest(bad),bad)
        with pytest.raises(ValueError,match=reason):
            compare_pinned_archive(tmp_path,digest(bad),sample,at)
    candles[0][4] = 11
    assert compare_pinned_archive(tmp_path,key,sample,at)["mismatch_count"] == 1
    candles[0][4] = 110
    class Client:
        def candles(self,*args):
            return candles
    actions = [dict(id=k, symbol="EXAMPLE.NS", kind=k, amount=n, effective_at=days[1]+"T03:45Z")
               for k,n in [("split",5),("bonus",1)]]
    def publish(events):
        ref = fyers.Reference(instruments=IDS, price_basis="raw", raw_price_source="Fixture", actions_source="Fixture",
            calendar_source="Fixture", settlement_source="Fixture", calendar_version="fixture", rules_version="fixture",
            raw_price_baseline_sha256=key, actions_complete_through="2026-12-10T12:00Z", actions=events,
            sessions=[dict(date=d, open=d+"T03:45Z", close=d+"T10:15Z", settlement="2026-12-11T12:00Z")
                      for d in [*days,"2026-12-09"]])
        return fyers.build_feed(ref, Client(), None, lambda:at, nse_source_directory=tmp_path)
    assert [b.close for b in publish(actions).bars] == [110,11,11]
    for wrong in [[],actions[:1],[dict(actions[0],amount=10)],actions+[dict(actions[0],id="again")],
                  [actions[0],dict(actions[1],effective_at=days[2]+"T03:45Z")]]:
        with pytest.raises(ValueError, match="exactly once"):
            publish(wrong)
    (tmp_path / digest(b"listing")).write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum mismatch"):
        publish(actions)


def test_incomplete_or_unreadable_baseline(tmp_path):
    def verify(manifest, days=(str(DAY),)):
        key = digest(manifest)
        atomic_json(tmp_path / key, manifest)
        verify_paper_baseline(tmp_path, key, IDS, days, [])
    def manifest(checksum):
        return dict(format="nse-cm-udiff-final-v1", reports={str(DAY):checksum})

    with pytest.raises(ValueError, match="format"):
        verify([])
    with pytest.raises(ValueError, match="dated final"):
        verify(dict(format="nse-cm-udiff-final-v1", reports={}))
    with pytest.raises(ValueError, match="sessions differ"):
        verify(manifest("a"*64), [])
    with pytest.raises(ValueError, match="invalid checksum"):
        verify(manifest("../reference.json"))
    for raw, reason in [(b"invalid ZIP", "invalid for"), (report(), "lacks matching")]:
        key = digest(raw)
        (tmp_path / key).write_bytes(raw)
        with pytest.raises(ValueError, match=reason):
            verify(manifest(key))


def test_baseline_verifies_only_its_pinned_window(tmp_path):
    from types import SimpleNamespace
    raw = report()
    key = digest(raw)
    (tmp_path / key).write_bytes(raw)
    manifest = dict(format="nse-cm-udiff-final-v1", reports={str(DAY):key})
    atomic_json(tmp_path / digest(manifest), manifest)
    original = SimpleNamespace(session=str(DAY), symbol="EXAMPLE.NS", open=10, high=12, low=9, close=11.10, volume=27)
    later = SimpleNamespace(session="2026-12-08", symbol="EXAMPLE.NS", open=14, high=15, low=13, close=14, volume=90)
    verify_paper_baseline(tmp_path, digest(manifest), IDS, [original.session, later.session], [original, later])
    original.close = 11.05
    with pytest.raises(ValueError, match="ClsPric disagrees"):
        verify_paper_baseline(tmp_path, digest(manifest), IDS, [original.session, later.session], [original, later])


def test_publisher_binds_baseline_and_rejects_changed_fields_before_replacement(tmp_path):
    raw = report()
    report_id = digest(raw)
    (tmp_path / report_id).write_bytes(raw)
    baseline = dict(format="nse-cm-udiff-final-v1", reports={str(DAY):report_id})
    key = digest(baseline)
    atomic_json(tmp_path / key, baseline)
    reference = dict(instruments=IDS, price_basis="raw", raw_price_source="NSE final close", actions_source="Fixture",
        calendar_source="Fixture", settlement_source="Fixture", calendar_version="fixture", rules_version="fixture",
        raw_price_baseline_sha256=key, actions_complete_through="2026-12-10T12:00Z", actions=[],
        sessions=[dict(date=day, open=f"{day}T03:45Z", close=f"{day}T10:15Z", settlement=f"{settle}T12:00Z")
                  for day,settle in [("2026-12-07","2026-12-08"),("2026-12-08","2026-12-09")]])
    path = tmp_path / "reference.json"
    atomic_json(path, reference)
    target = tmp_path / "fyers-IN-1d.json"
    stamp = int(datetime.fromisoformat("2026-12-07T00:00:00+05:30").timestamp())
    class Client:
        close = 11.05
        def candles(self, *args):
            return [[stamp, 10, 12, 9, self.close, 27]]
    client = Client()
    kwargs = dict(clock=lambda: datetime(2026, 12, 7, 13, tzinfo=timezone.utc), nse_source_directory=tmp_path)
    with pytest.raises(ValueError, match="ClsPric disagrees"):
        fyers.publish(path, tmp_path, client, **kwargs)
    assert not target.exists()
    client.close = 11.10
    assert fyers.publish(path, tmp_path, client, **kwargs) == 1
    original = target.read_bytes()
    assert key in fyers.Feed.model_validate_json(original).source
    assert fyers.publish(path, tmp_path, client, **kwargs) == 1
    (tmp_path / report_id).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        fyers.publish(path, tmp_path, client, **kwargs)
    assert target.read_bytes() == original
    (tmp_path / report_id).write_bytes(raw)
    with pytest.raises(ValueError, match="both"):
        fyers.publish(path, tmp_path, client, clock=kwargs["clock"])
    del reference["raw_price_baseline_sha256"]
    atomic_json(path, reference)
    with pytest.raises(ValueError, match="identity"):
        fyers.publish(path, tmp_path, client, clock=kwargs["clock"])
    assert target.read_bytes() == original
