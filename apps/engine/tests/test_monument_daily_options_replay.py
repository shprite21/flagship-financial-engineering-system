from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

import pytest

from evidence.storage import canonical
from monument import daily_options_replay as m

DAYS = tuple(date(2026,12,d) for d in (14,15,16,17,18,21))
ID_CALL, ID_PUT = "c"*64,"d"*64


def at(day,h=3,minute=45):
    return datetime.combine(day,time(h,minute),tzinfo=timezone.utc)


@dataclass(frozen=True)
class Bar:
    contract_id: str
    instrument_version: str
    side: str
    strike_paise: int
    open_paise: int | None
    close_paise: int | None
    lot: int = 50
    volume: int = 100
    kind: str = "IDO"
    expiry: date = DAYS[4]
    listed_expiry: date = DAYS[4]
    settlement_paise: int | None = 349_999  # Must not be treated as a payoff.


@dataclass(frozen=True)
class Archive:
    session: date
    received: datetime
    rows: tuple[Bar,...]
    archive: str = "a"*64
    classification: str = "synthetic-fixture"
    allowed_purposes: tuple[str,...] = ("retrospective-backtest",)
    rights: str | None = None

    def model_dump(self,mode="json"):
        row = asdict(self)
        for bar in row["rows"]:
            bar["expiry"] = bar["expiry"].isoformat()
            bar["listed_expiry"] = bar["listed_expiry"].isoformat()
        row.update(session=self.session.isoformat(),received=self.received.isoformat())
        return row


def report(day,opens=(1000,1200),closes=(1100,1300),* , received=None):
    rows=tuple(Bar(key,hex(day.day)[2:].zfill(64),side,2500000,a,b)
               for key,side,a,b in zip((ID_CALL,ID_PUT),("CE","PE"),opens,closes,strict=True))
    return Archive(day,received or at(day,12,0),rows)


def request(**kwargs):
    value = dict(classification="synthetic-fixture",
                 calendar=tuple(m.Session(day=d,opened=at(d),closed=at(d,10,0)) for d in DAYS),
                 calendar_identity="e"*64,calendar_known_at=at(DAYS[0],1,0),
                 terms_session=DAYS[0],decision_at=at(DAYS[0],12,30),decision_evidence="b"*64,
                 observed_through=at(DAYS[3],12,30),contracts=(ID_CALL,ID_PUT),lots_per_leg=1,
                 max_loss_paise=130_000,starting_cash_paise=200_000,exit_after_sessions=1)
    return m.Request(**(value|kwargs))


def test_next_daily_open_exact_cash_and_fee_reserve():
    req=request()
    reports=[report(DAYS[0],(900,1100)),report(DAYS[1]),report(DAYS[2],(1500,1400))]
    b=m.replay(req,reports)["body"]
    entry,exit_=b["events"]
    assert b["status"]=="closed" and b["execution"]=="disabled"
    assert entry["effective"]==at(DAYS[1]).isoformat() and exit_["effective"]==at(DAYS[2]).isoformat()
    assert entry["cash_after_paise"]==200_000-(1000+1200)*50-4000
    assert b["final_cash_paise"]==entry["cash_after_paise"]+(1500+1400)*50-4000
    assert b["realized_pnl_paise"]==(1500+1400-1000-1200)*50-8000
    assert b["fees_paid_paise"]==8000 and b["open_lots_per_leg"]==0
    assert b["reserved_fee_paise"]==0 and len(entry["legs"])==2
    single=m.replay(request(observed_through=at(DAYS[1],12,10)),reports)["body"]
    assert single["reserved_fee_paise"]==4000 and single["available_cash_paise"]==200_000-118_000
    assert single["marks"][0]["net_asset_value_paise"]==200_000-114_000+(1100+1300)*50


def test_exact_same_open_is_not_after_decision_and_no_backdate():
    adjusted=request(decision_at=at(DAYS[1]))
    reports=[report(d) for d in DAYS[:4]]
    b=m.replay(adjusted,reports)["body"]
    assert b["events"][0]["effective"]==at(DAYS[2]).isoformat()
    assert b["events"][0]["effective"]>adjusted.decision_at.isoformat()
    too_late=[report(DAYS[0],received=at(DAYS[1],12,0)),*reports[1:]]
    with pytest.raises(ValueError,match="not known"):
        m.replay(adjusted,too_late)


def test_delayed_entry_evidence_misses_predeclared_exit():
    reports=[report(DAYS[0]),report(DAYS[1],received=at(DAYS[2],5,0)),report(DAYS[2]),report(DAYS[3])]
    body=m.replay(request(),reports)["body"]
    assert body["status"]=="exit_unpriced_or_missed"
    assert len(body["events"])==1 and body["open_lots_per_leg"]==1
    assert body["realized_pnl_paise"] is None
    assert body["incidents"][0]["reason"]=="entry_receipt_not_known_before_exit_open"


def test_missing_or_zero_volume_leg_and_calendar_gap_never_roll_forward():
    one=report(DAYS[1])
    base=report(DAYS[0])
    future=report(DAYS[2])
    for damaged in (replace(one,rows=one.rows[:1]),
                    replace(one,rows=(one.rows[0],replace(one.rows[1],volume=0))),
                    replace(one,rows=(replace(one.rows[0],lot=25),one.rows[1]))):
        b=m.replay(request(),[base,damaged,future])["body"]
        assert b["status"]=="entry_ineligible" and b["events"]==[] and b["final_cash_paise"]==200_000
        assert b["entry_session"]==str(DAYS[1])
    missing=m.replay(request(),[base,future])["body"]
    assert missing["status"]=="entry_pending_report" and missing["events"]==[]
    assert missing["incidents"][0]["day"]==str(DAYS[1])


def test_mark_uses_close_without_reserve_double_count_and_no_carry():
    future = report(DAYS[3],closes=(1200,None))
    reports=[report(DAYS[0]),report(DAYS[1]),future]
    b=m.replay(request(exit_after_sessions=None),reports)["body"]
    assert b["status"]=="open" and b["realized_pnl_paise"] is None
    assert b["marks"][0]["net_asset_value_paise"]==206000
    assert [v["net_asset_value_paise"] for v in b["marks"][1:]]==[None,None]
    assert all(v["non_executable"] for v in b["marks"])
    assert b["available_cash_paise"]==82000


def test_expiry_requires_independently_explicit_final_reference():
    reports=[report(d) for d in DAYS[:5]]
    no_ref=request(exit_after_sessions=None,observed_through=at(DAYS[4],12,1))
    unresolved=m.replay(no_ref,reports)["body"]
    assert unresolved["status"]=="expiry_settlement_unavailable"
    assert unresolved["open_lots_per_leg"]==1 and unresolved["realized_pnl_paise"] is None
    ref=m.SyntheticFinalReference(expiry=DAYS[4],final_index_paise=2503500,effective=at(DAYS[4],10,0),
                                  received=at(DAYS[4],12,0),source="e"*64)
    closed=m.replay(no_ref.model_copy(update={"final_reference":ref}),reports)["body"]
    payout=closed["events"][-1]
    assert closed["closed_via"]=="explicit_synthetic_final_reference"
    assert [row["price_paise"] for row in payout["legs"]]==[3500,0]  # exact intrinsic, not daily settlement column
    assert closed["realized_pnl_paise"]==3500*50-110000-8000
    after=ref.model_copy(update={"received":at(DAYS[4],15,0)})
    same=m.replay(no_ref.model_copy(update={"final_reference":after}),reports)["body"]
    assert same==unresolved and same["config"]["final_reference"] is None


def test_lot_fee_caps_rights_and_future_archive_causality():
    earlier=request(observed_through=at(DAYS[1],12,1))
    reports=[report(DAYS[0]),report(DAYS[1]),report(DAYS[2])]
    assert m.replay(earlier,reports)==m.replay(earlier,reports[:2])
    low=request(max_loss_paise=117_999)
    assert m.replay(low,reports)["body"]["status"]=="entry_ineligible_budget"
    with pytest.raises(ValueError,match="Private replay"):
        m.replay(request(classification="private-retrospective"),reports)
    limited=replace(reports[0],allowed_purposes=("retrospective-research",))
    with pytest.raises(ValueError,match="backtest scope"):
        m.replay(request(),[limited,*reports[1:]])


def test_closed_costs_reconcile_multiple_whole_lots():
    req=request(lots_per_leg=2,starting_cash_paise=500000,max_loss_paise=260000,
                fees=m.Fees(entry_per_lot_per_leg_paise=200,exit_per_lot_per_leg_paise=100))
    reports=[report(DAYS[0]),report(DAYS[1]),report(DAYS[2],(870,920))]
    b=m.replay(req,reports)["body"]
    assert b["events"][0]["legs"][0]["units"]==100
    assert b["events"][-1]["legs"][1]["whole_lots"]==2
    assert b["realized_pnl_paise"]==(870+920-1000-1200)*100-1200


def test_private_boundary_reparses_each_original_and_does_not_overwrite(tmp_path,monkeypatch):
    from data import nse_fo_daily as ingest
    pin = "f"*64
    private = [replace(report(d),classification="private-retrospective",rights=pin,archive=c*64)
               for d,c in zip(DAYS[:3],("1","2","3"),strict=True)]
    by_raw = {b"test-capture-"+str(i).encode():a for i,a in enumerate(private)}
    seen=[]
    monkeypatch.setattr(ingest,"checked_export",lambda raw:by_raw[raw])
    monkeypatch.setattr(ingest,"load_receipt",lambda path:path.name)

    def check(raw, original, receipt, rights, *, approved_rights_id, as_of):
        assert approved_rights_id==pin and as_of.tzinfo is not None
        seen.append((original.name,receipt,rights.name))
        return by_raw[raw]

    monkeypatch.setattr(ingest,"replay_export",check)
    record=[]
    captures=[]
    for i,(raw,a) in enumerate(by_raw.items()):
        f=tmp_path/f"normalized{i}.json"
        f.write_bytes(raw)
        captures.append(f)
        record.append(dict(archive=a.archive,original=f"original{i}.zip",receipt=f"receipt{i}.json",
                           rights="reviewed-test-scope.json"))
    proof=tmp_path/"private-proof.json"
    proof.write_text(canonical(record))
    req=request(classification="private-retrospective")
    with pytest.raises(ValueError,match="pinned private scope"):
        m.replay_private(req,captures,proof,"e"*64)
    assert seen==[]
    out=m.replay_private(req,captures,proof,pin)
    assert seen==[(f"original{i}.zip",f"receipt{i}.json","reviewed-test-scope.json") for i in range(3)]
    assert out["body"]["status"]=="closed"
    save=tmp_path/"local-private.json"
    m.save_private(save,out)
    m.save_private(save,out)
    with pytest.raises(ValueError,match="refusing to overwrite"):
        m.save_private(save,{"different":True})
    assert save.read_bytes()==canonical(out).encode()


def test_cli_normalizes_source_fixture_and_verifies_exact_replay(tmp_path):
    from data import nse_fo_daily as ingest
    captures=[]
    identifiers=None
    for day in DAYS[:3]:
        raw,receipt=ingest.fixture_files(day)
        src=tmp_path/f"{day}.zip"
        src.write_bytes(raw)
        normalized=ingest.inspect_archive(src,receipt)
        keys=tuple(row.contract_id for row in normalized.rows
                   if row.kind=="IDO" and row.strike_paise==2500000)
        assert len(keys)==2 and (identifiers is None or identifiers==keys)
        identifiers=keys
        encoded=tmp_path/f"{day}.json"
        encoded.write_bytes(ingest.export_archive(normalized))
        captures += ["--archive",str(encoded)]
    config=request(contracts=identifiers,max_loss_paise=1_250_000,starting_cash_paise=1_500_000)
    req=tmp_path/"request.json"
    req.write_bytes(canonical(config.model_dump(mode="json")).encode())
    engine=Path(m.__file__).resolve().parents[1]
    cmd=[sys.executable,"-B","-m","monument.daily_options_replay",str(req),*captures]
    raw=subprocess.check_output(cmd,cwd=engine)
    expected=json.loads(raw)
    b=expected["body"]
    assert b["status"]=="closed" and b["execution"]=="disabled"
    assert b["realized_pnl_paise"]==-8000  # fixture holds constant daily OPEN and only ledger fees reduce NAV
    assert all(row["units"]==65 for event in b["events"] for row in event["legs"])
    saved=tmp_path/"daily-result.json"
    saved.write_bytes(canonical(expected).encode()+b"\r\n")
    assert json.loads(subprocess.check_output([*cmd,"--verify",str(saved)],cwd=engine))["verified"]
    assert subprocess.check_output(cmd,cwd=engine)==raw
    bad=tmp_path/"blocked-private.json"
    bad.write_bytes(canonical(config.model_dump(mode="json")|{"classification":"private-retrospective"}).encode())
    refused=subprocess.run([*cmd[:4],str(bad),*captures],cwd=engine,capture_output=True,check=False)
    assert refused.returncode!=0 and not refused.stdout
