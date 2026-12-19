"""Offline modeled daily NIFTY option cashflow replay. Never a quote or order service."""
from datetime import date, datetime, timezone
import os
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from data.index_chain import Digest, Instant, Record
from evidence.json_cli import remove_record_terminator
from evidence.storage import canonical, digest

KIND = "monument_daily_options_replay_v1"
SOURCE = digest(Path(__file__).read_bytes())
Classification = Literal["synthetic-fixture", "private-retrospective"]


class Session(Record):
    day: date
    opened: Instant
    closed: Instant

    @model_validator(mode="after")
    def valid(self):
        if not self.opened.date() == self.closed.date() == self.day or self.opened >= self.closed:
            raise ValueError("Explicit same-date UTC session open must precede close")
        return self


class Fees(Record):
    entry_per_lot_per_leg_paise: int = Field(default=2000, ge=0, le=1_000_000)
    exit_per_lot_per_leg_paise: int = Field(default=2000, ge=0, le=1_000_000)
    expiry_per_lot_per_leg_paise: int = Field(default=2000, ge=0, le=1_000_000)


class SyntheticFinalReference(Record):
    classification: Literal["synthetic-final-index"] = "synthetic-final-index"
    expiry: date
    final_index_paise: int = Field(gt=0, le=10**10)
    effective: Instant
    received: Instant
    source: Digest


class Request(Record):
    classification: Classification
    calendar: tuple[Session, ...] = Field(min_length=2, max_length=1500)
    calendar_identity: Digest
    calendar_known_at: Instant
    terms_session: date
    decision_at: Instant
    decision_evidence: Digest
    observed_through: Instant
    contracts: tuple[Digest, ...] = Field(min_length=1, max_length=2)
    lots_per_leg: int = Field(ge=1, le=20)
    max_loss_paise: int = Field(gt=0, le=10**13)
    starting_cash_paise: int = Field(gt=0, le=10**13)
    # None means hold to expiry unless quote/evidence remains unresolved.
    exit_after_sessions: int | None = Field(default=None, ge=1, le=126)
    fees: Fees = Fees()
    final_reference: SyntheticFinalReference | None = None

    @model_validator(mode="after")
    def valid(self):
        if (self.calendar_known_at > self.decision_at or self.decision_at > self.observed_through or
                len(set(self.contracts)) != len(self.contracts) or
                any(a.day >= b.day or a.closed >= b.opened for a,b in zip(self.calendar, self.calendar[1:]))):
            raise ValueError("Use ordered non-overlapping sessions, distinct legs and a prior-known calendar/decision")
        known = {s.day:s for s in self.calendar}
        if self.terms_session not in known or known[self.terms_session].closed > self.decision_at:
            raise ValueError("Contract selection requires a closed source session before the decision")
        if self.final_reference is not None:
            ref = self.final_reference
            if (self.classification != "synthetic-fixture" or ref.expiry not in known
                    or ref.effective != known[ref.expiry].closed or ref.received < ref.effective):
                raise ValueError("Only explicit synthetic final index evidence at stated expiry close is supported")
        return self


def archive_id(report):
    return digest(report.model_dump(mode="json"))


def terms(row):
    return (row.contract_id, row.kind, row.expiry, row.listed_expiry, row.side, row.strike_paise, row.lot)


def match_rows(report, ids):
    if report is None:
        return None
    mapped = {row.contract_id:row for row in report.rows}
    if len(mapped) != len(report.rows):
        raise ValueError("Ambiguous contract identity in normalized archive")
    return [mapped.get(key) for key in ids]


def check_structure(rows):
    if any(row is None or row.kind != "IDO" or row.side not in ("CE", "PE")
           or not row.strike_paise or row.lot <= 0 for row in rows):
        raise ValueError("Full dated NIFTY option terms must be known at the decision")
    if len(rows) == 2:
        a,b = sorted(rows, key=lambda row:row.side)
        if (a.side,b.side) != ("CE","PE") or a.strike_paise < b.strike_paise or a.expiry != b.expiry:
            raise ValueError("Two legs must be a long same-expiry straddle/strangle; no short or unmatched hedge")


def replay(req, reports):
    """Convenience entry for known synthetic fixtures; private data uses local reparse."""
    if req.classification != "synthetic-fixture":
        raise ValueError("Private replay needs separately revalidated archives and written retrospective-backtest rights")
    return _replay(req, reports)


def _replay(req, reports):
    calendar = {s.day:s for s in req.calendar}
    available = {}
    for report in reports:
        if report.classification != req.classification or "retrospective-backtest" not in report.allowed_purposes:
            raise ValueError("Archive classification or retrospective-backtest scope differs")
        if report.received > req.observed_through:
            # Later receipts cannot alter this point-in-time result.
            continue
        if report.session not in calendar:
            raise ValueError("Archive session is outside the explicit calendar")
        if report.received < calendar[report.session].closed or report.session in available:
            raise ValueError("Conflicting or premature completed daily report")
        available[report.session] = report
    base = available.get(req.terms_session)
    if base is None or base.received > req.decision_at:
        raise ValueError("Contract selection was not known at the recorded decision")
    frozen = match_rows(base, req.contracts)
    check_structure(frozen)
    expiry = frozen[0].expiry
    if req.final_reference is not None and req.final_reference.expiry != expiry:
        raise ValueError("Final index reference names a different expiry")
    units = [row.lot*req.lots_per_leg for row in frozen]
    fee_scale = req.lots_per_leg*len(units)
    fee_open = req.fees.entry_per_lot_per_leg_paise*fee_scale
    fee_close = req.fees.exit_per_lot_per_leg_paise*fee_scale
    fee_expiry = req.fees.expiry_per_lot_per_leg_paise*fee_scale
    cash = req.starting_cash_paise
    reserve = 0
    events, marks, incidents = [], [], []
    used = {base.session: archive_id(base)}
    calendar_rows = list(req.calendar)
    entry_i = next((i for i,s in enumerate(calendar_rows) if s.opened > req.decision_at), None)

    def observe(session, field):
        report = available.get(session.day)
        if report is None:
            return None, None, "completed_report_missing_or_not_yet_received"
        used[session.day] = archive_id(report)
        selected = match_rows(report, req.contracts)
        if not all(row and terms(row) == terms(old) for row,old in zip(selected, frozen, strict=True)):
            return report, None, "contract_missing_or_terms_changed"
        if not all(getattr(row, field) is not None and getattr(row, field)>0 for row in selected):
            return report, None, "price_missing_or_nonpositive"
        if field == "open_paise" and any(row.volume == 0 for row in selected):
            return report, None, "zero_daily_volume_not_open_price_evidence"
        return report, selected, None

    def fill(kind, effective, report, rows, prices, fee, direction, *, reference=None):
        nonlocal cash, reserve
        before = cash
        notional = sum(qty*price for qty,price in zip(units, prices, strict=True))
        cash += direction*notional - fee
        if cash < 0:
            raise ValueError("Negative replay cash")
        known = report.received if report else max(reference.received, entry_known)
        legs = [dict(contract=old.contract_id, side=old.side, whole_lots=req.lots_per_leg, units=qty,
                     dated_instrument_version=rows[i].instrument_version if rows else None,
                     price_paise=prices[i]) for i,(old,qty) in enumerate(zip(frozen,units,strict=True))]
        body = dict(sequence=len(events)+1, previous=events[-1]["id"] if events else req.decision_evidence,
                    action=kind, effective=effective.isoformat(), evidence_known_at=known.isoformat(),
                    gross_paise=direction*notional, fee_paise=fee, cash_before_paise=before,
                    cash_after_paise=cash, legs=legs, daily_archive=report.archive if report else None,
                    final_reference=reference.source if reference else None)
        events.append(dict(id=digest(body), **body))
        if direction > 0:
            reserve = 0

    status, opened, closing = "entry_pending_session", False, None
    if entry_i is not None:
        entry_session = calendar_rows[entry_i]
        if entry_session.day > expiry:
            status = "entry_ineligible_after_expiry"
        elif entry_session.opened <= req.observed_through:
            report, rows, reason = observe(entry_session,"open_paise")
            if reason:
                status = ("entry_pending_report" if report is None else "entry_ineligible")
                incidents.append(dict(day=str(entry_session.day), stage="entry", reason=reason))
            else:
                debit = sum(qty*row.open_paise for qty,row in zip(units,rows,strict=True)) + fee_open
                required = debit + max(fee_close, fee_expiry)
                if required > cash or required > req.max_loss_paise:
                    status = "entry_ineligible_budget"
                    incidents.append(dict(day=str(entry_session.day), stage="entry",
                                          reason="package_premium_and_remaining_fee_reserve_exceed_budget"))
                else:
                    reserve = max(fee_close,fee_expiry)
                    fill("modeled_daily_open_entry",entry_session.opened,report,rows,
                         [r.open_paise for r in rows],fee_open,-1)
                    opened = True
                    status = "open"
                    entry_known = report.received

    if opened:
        for j,session in enumerate(calendar_rows[entry_i:],start=entry_i):
            if session.day > expiry or session.opened > req.observed_through:
                break
            if req.exit_after_sessions is not None and j == entry_i+req.exit_after_sessions:
                if session.opened <= entry_known:
                    incidents.append(dict(day=str(session.day),stage="exit",reason="entry_receipt_not_known_before_exit_open"))
                else:
                    report, rows, reason = observe(session,"open_paise")
                    if reason:
                        incidents.append(dict(day=str(session.day),stage="exit",reason=reason))
                    else:
                        fill("modeled_daily_open_exit",session.opened,report,rows,
                             [r.open_paise for r in rows],fee_close,1)
                        closing, status = "open_reference", "closed"
                        break
            if session.closed <= req.observed_through:
                report, rows, reason = observe(session,"close_paise")
                valuation = None if reason else sum(q*r.close_paise for q,r in zip(units,rows,strict=True))
                marks.append(dict(day=str(session.day), effective=session.closed.isoformat(),
                                  evidence_known_at=max(entry_known,report.received).isoformat() if report else None,
                                  close_premium_value_paise=valuation, net_asset_value_paise=(
                                      None if valuation is None else cash + valuation), reason=reason,
                                  execution="disabled", non_executable=True,
                                  zero_volume_legs=None if rows is None else sum(r.volume == 0 for r in rows)))
        if closing is None:
            expiry_session = calendar.get(expiry)
            if expiry_session is None and expiry < req.observed_through.date():
                status = "expiry_calendar_missing"
            elif expiry_session is not None and expiry_session.closed <= req.observed_through:
                ref = req.final_reference
                if ref is None or ref.received > req.observed_through:
                    status = "expiry_settlement_unavailable"
                else:
                    prices = [max(0, (ref.final_index_paise-r.strike_paise) if r.side == "CE"
                                  else (r.strike_paise-ref.final_index_paise)) for r in frozen]
                    fill("synthetic_expiry_cash_settlement",ref.effective,None,None,prices,fee_expiry,1,
                         reference=ref)
                    closing, status = "explicit_synthetic_final_reference", "closed"
            elif any(r["stage"]=="exit" for r in incidents):
                status = "exit_unpriced_or_missed"

    holding = opened and closing is None
    movement = sum(e["gross_paise"] - e["fee_paise"] for e in events)
    if (len(events) > 2 or cash != req.starting_cash_paise + movement or cash < reserve
            or events and events[-1]["cash_after_paise"] != cash):
        raise ValueError("Option cash or terminal lot conservation failed")
    # A not-yet-known final settlement price or source cannot leak in the
    # replay output, even if supplied to the verifier during historical study.
    config = req.model_dump(mode="json")
    if req.final_reference is not None and req.final_reference.received > req.observed_through:
        config["final_reference"] = None
    body = dict(protocol=KIND, source=SOURCE, classification=req.classification,
                execution="disabled", signal="NO SIGNAL", pricing="reported_daily_open_proxy", status=status,
                config=config, entry_session=str(calendar_rows[entry_i].day) if entry_i is not None else None,
                leg_terms=[dict(contract_id=r.contract_id, expiry=str(r.expiry), option_side=r.side,
                                strike_paise=r.strike_paise, lot=r.lot, premium_multiplier=1) for r in frozen],
                original_cash_paise=req.starting_cash_paise, final_cash_paise=cash, reserved_fee_paise=reserve,
                available_cash_paise=cash-reserve, open_lots_per_leg=req.lots_per_leg if holding else 0,
                realized_pnl_paise=cash-req.starting_cash_paise if status=="closed" else None,
                closed_via=closing, fees_paid_paise=sum(e["fee_paise"] for e in events), events=events,
                marks=marks, incidents=incidents,
                observed_archives=[dict(day=str(day), normalized_sha256=key, raw_sha256=available[day].archive,
                                        reviewed_scope=getattr(available[day],"rights",None))
                                   for day,key in sorted(used.items())],
                limitations=["Modeled reference only, never executed fills, historical quotes or real orders.",
                             "Both long legs use the same scheduled date as a synthetic package. No atomic venue, depth, queue or size-at-open proof.",
                             "Timed exits must be strictly later than entry evidence receipt; missed sessions are not backfilled.",
                             "Archive filename, reporting session and reported OPEN are not receipt evidence or transaction timestamps.",
                             "Fees are research assumptions, not an official schedule. Private official expiry inputs are not supported."])
    return dict(id=digest(dict(kind=KIND,body=body)), body=body)


def load_record(path, limit):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Oversized offline replay input")
    return remove_record_terminator(raw)


def read_archives(paths):
    from data.nse_fo_daily import checked_export
    if not 1 <= len(paths) <= 180:
        raise ValueError("Supply 1–180 daily normalized archives")
    archives = []
    for path in paths:
        archive = checked_export(load_record(path, 50_000_000))
        if archive.classification != "synthetic-fixture":
            raise ValueError("Private daily replay requires matching raw source and written scope; this CLI accepts synthetic only")
        archives.append(archive)
    return archives


class PrivateProof(Record):
    archive: Digest
    original: str = Field(min_length=1,max_length=4096)
    receipt: str = Field(min_length=1,max_length=4096)
    rights: str = Field(min_length=1,max_length=4096)


def replay_private(req, paths, proof_file, reviewed_rights_id):
    """Reparse exact original local private bytes only after reviewed scope is supplied."""
    from data.nse_fo_daily import checked_export, load_receipt, replay_export

    if req.classification != "private-retrospective" or not 1 <= len(paths) <= 180:
        raise ValueError("Private input classification or archive count differs")
    pin = TypeAdapter(Digest).validate_python(reviewed_rights_id)
    proofs = TypeAdapter(tuple[PrivateProof,...]).validate_json(load_record(proof_file,1_000_000))
    records = {proof.archive:proof for proof in proofs}
    if len(records) != len(proofs) or len(records) != len(paths):
        raise ValueError("Supply one distinct raw archive/receipt/written scope record per package")
    reviewed_now = datetime.now(timezone.utc)
    result = []
    for path in paths:
        raw = load_record(path,24_000_000)
        envelope = checked_export(raw)
        proof = records.pop(envelope.archive,None)
        if (proof is None or envelope.classification != "private-retrospective"
                or envelope.rights != pin or "retrospective-backtest" not in envelope.allowed_purposes):
            raise ValueError("Exact pinned private scope with retrospective-backtest permission is required")
        root = proof_file.parent
        checked = replay_export(raw,root/proof.original,load_receipt(root/proof.receipt),root/proof.rights,
                                approved_rights_id=pin,as_of=reviewed_now)
        if checked != envelope or "retrospective-backtest" not in checked.allowed_purposes:
            raise ValueError("Normalized archive does not match rights-checked original")
        result.append(checked)
    return _replay(req,result)


def save_private(path, body):
    exact = canonical(body).encode()
    try:
        fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        if load_record(path,5_000_000) != exact:
            raise ValueError("Existing private output differs; refusing to overwrite") from None
        return
    with os.fdopen(fd,"wb") as stream:
        stream.write(exact)
        stream.flush()
        os.fsync(stream.fileno())


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request",type=Path)
    parser.add_argument("--archive",action="append",type=Path,required=True)
    parser.add_argument("--verify",type=Path)
    parser.add_argument("--private-proof",type=Path,
                        help="Local raw archive, receipt, and written scope map")
    parser.add_argument("--reviewed-rights-id",help="Independent reviewed-rights record ID, not a self-assertion")
    parser.add_argument("--private-output",type=Path,help="Private report file; no raw prices written to stdout")
    args = parser.parse_args()
    private = bool(args.private_proof or args.reviewed_rights_id or args.private_output)
    try:
        config = Request.model_validate_json(load_record(args.request,2_000_000))
        private = private or config.classification=="private-retrospective"
        if private:
            if (not args.private_proof or not args.reviewed_rights_id or
                    bool(args.private_output) == bool(args.verify)):
                raise ValueError("Explicit written review pin, local proof, and private output or verify are required")
            computed = replay_private(config,args.archive,args.private_proof,args.reviewed_rights_id)
        else:
            computed = replay(config,read_archives(args.archive))
        if args.verify is not None:
            raw = load_record(args.verify,5_000_000)
            if raw != canonical(computed).encode():
                raise ValueError("Saved daily replay does not match the supplied evidence")
            computed = dict(id=computed["id"],verified=True,execution="disabled")
        elif private:
            save_private(args.private_output,computed)
            computed = dict(id=computed["id"],saved_private=True,execution="disabled")
        print(canonical(computed))
    except (OSError,ValueError,TypeError,ImportError) as exc:
        parser.error("Private daily replay denied: check local proof, reviewed scope or output." if private else str(exc))


if __name__ == "__main__":
    main()
