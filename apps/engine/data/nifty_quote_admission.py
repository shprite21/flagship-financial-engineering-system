"""Read-only structural preflight for a local, explicitly scoped NIFTY L1 bundle."""

from collections import Counter, defaultdict
from datetime import date, timedelta, timezone
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from data.fyers_policy import require_research_rights
from data.index_chain import Digest, Identifier, Instant, Record
from evidence.storage import digest

POLICY = "nifty-private-l1-preflight-v1"
MICROSECOND = timedelta(microseconds=1)
IST = timezone(timedelta(hours=5, minutes=30))
MAX_DELAY_US = 3_000_000  # Conservative test guard; not a production feed SLA.
MAX_ROWS = 200_000
MAX_STREAM_BYTES = 128 * 1024**2
MAX_META_BYTES = 4 * 1024**2
MAX_LINE_BYTES = 8192
MAX_CONTRACTS = 4096
MAX_VERSIONS_PER_KEY = 16
PositiveInt = Annotated[int, Field(ge=1, le=10**12)]
NonnegativeInt = Annotated[int, Field(ge=0, le=10**12)]


class AdmissionError(ValueError):
    """Stable, redacted reason code for a rejected local bundle."""


class FileIdentity(Record):
    sha256: Digest
    bytes: int = Field(gt=0, le=MAX_STREAM_BYTES)


class Inputs(Record):
    calendar: FileIdentity
    instruments: FileIdentity
    quotes: FileIdentity


class RightsRecord(Record):
    purpose: Literal["synthetic-test", "private-local-research"]
    evidence_sha256: Digest
    valid_from_utc: Instant
    valid_until_utc: Instant
    shared_export: bool = Field(strict=True)

    @model_validator(mode="after")
    def interval(self):
        if self.shared_export:
            raise ValueError("Shared export is not supported")
        if self.valid_from_utc >= self.valid_until_utc:
            raise ValueError("Empty rights interval")
        return self


class Manifest(Record):
    version: int = Field(strict=True, ge=1, le=1)
    classification: Literal["synthetic-fixture", "prospective-private"]
    provider: Literal["synthetic-v1", "fyers", "upstox", "nse-order-trade", "other-candidate"]
    exchange: Literal["NSE"]
    segment: Literal["NSE-FO"]
    product: Literal["NIFTY50-OPTIONS"]
    exchange_clock: Literal["utc-normalized"]
    receipt_clock: Literal["synthetic", "observed-client", "modeled", "exchange-only"]
    source_format_sha256: Digest
    source_calendar_sha256: Digest
    source_master_sha256: Digest
    capture_evidence_sha256: Digest
    normalizer_version: Identifier
    event_start_utc: Instant
    event_end_utc: Instant
    receipt_cutoff_utc: Instant
    quote_count: int = Field(ge=1, le=MAX_ROWS)
    rights: RightsRecord
    inputs: Inputs

    @model_validator(mode="after")
    def scope(self):
        synthetic = self.classification == "synthetic-fixture"
        if synthetic != (self.provider == "synthetic-v1") or synthetic != (
                self.rights.purpose == "synthetic-test") or synthetic != (
                self.receipt_clock == "synthetic"):
            raise ValueError("Inconsistent fixture identity")
        if not (self.rights.valid_from_utc <= self.event_start_utc
                < self.event_end_utc <= self.receipt_cutoff_utc < self.rights.valid_until_utc):
            raise ValueError("Capture window outside rights interval")
        return self


class Session(Record):
    session_date: date
    open_utc: Instant
    close_utc: Instant
    known_from_utc: Instant
    source_sha256: Digest

    @model_validator(mode="after")
    def times(self):
        if (not self.known_from_utc <= self.open_utc < self.close_utc or
                any(t.astimezone(IST).date() != self.session_date
                    for t in (self.open_utc, self.close_utc))):
            raise ValueError("Invalid scheduled exchange session")
        return self


class InstrumentVersion(Record):
    instrument_id: Identifier
    parent: Literal["NIFTY50"]
    side: Literal["CE", "PE"]
    settlement: Literal["cash"]
    style: Literal["European"]
    currency: Literal["INR"]
    strike_paise: PositiveInt
    tick_paise: int = Field(ge=1, le=10**4)
    lot_units: int = Field(ge=1, le=10**6)
    cash_multiplier: int = Field(ge=1, le=10**6)
    expiry_utc: Instant
    last_trade_utc: Instant
    valid_from_utc: Instant
    valid_until_utc: Instant
    known_from_utc: Instant
    known_until_utc: Instant | None = None
    source_sha256: Digest

    @model_validator(mode="after")
    def intervals(self):
        if (not self.valid_from_utc < self.last_trade_utc <= min(
                self.expiry_utc, self.valid_until_utc)
                or self.known_until_utc is not None
                and self.known_from_utc >= self.known_until_utc):
            raise ValueError("Invalid instrument version interval")
        return self

    def version_id(self):
        return digest(self.model_dump(mode="json"))


class Quote(Record):
    version_id: Digest
    instrument_id: Identifier
    session_date: date
    local_sequence: int = Field(ge=1, le=MAX_ROWS)
    event_utc: Instant
    received_utc: Instant
    bid_ticks: PositiveInt | None
    ask_ticks: PositiveInt | None
    bid_units: NonnegativeInt | None
    ask_units: NonnegativeInt | None


Calendar = TypeAdapter(Annotated[tuple[Session, ...], Field(min_length=1, max_length=366)])
Master = TypeAdapter(Annotated[
    tuple[InstrumentVersion, ...], Field(min_length=1, max_length=MAX_CONTRACTS)
])


def _distinct(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON fields")
        result[name] = value
    return result


def _decode(raw, adapter, code):
    try:
        json.loads(raw, object_pairs_hook=_distinct)
        return adapter.validate_json(raw)
    except (ValueError, RecursionError):
        raise AdmissionError(code) from None


def _read_file(path):
    # Never pass arbitrary manifest paths, URLs, named pipes or symlink files.
    if path.is_symlink() or not path.is_file():
        raise AdmissionError("expected_fixed_regular_file")
    return path.open("rb")


def _checked_input(raw, identity, code):
    if len(raw) != identity.bytes or sha256(raw).hexdigest() != identity.sha256:
        raise AdmissionError(code)


def _metadata(path, limit, identity=None):
    with _read_file(path) as stream:
        raw = stream.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise AdmissionError("metadata_size_outside_limits")
    if identity is not None:
        _checked_input(raw, identity, "metadata_identity_mismatch")
    return raw


def _overlap(a_start, a_end, b_start, b_end):
    return (a_end is None or b_start < a_end) and (b_end is None or a_start < b_end)


def _check_aliases(instruments):
    by_symbol, by_terms = defaultdict(list), defaultdict(list)
    for item in instruments:
        by_symbol[item.instrument_id].append(item)
        by_terms[item.expiry_utc, item.strike_paise, item.side].append(item)
    for versions in (*by_symbol.values(), *by_terms.values()):
        if len(versions) > MAX_VERSIONS_PER_KEY:
            raise AdmissionError("too_many_contract_versions")
        for a, b in combinations(versions, 2):
            if (_overlap(a.valid_from_utc, a.valid_until_utc, b.valid_from_utc, b.valid_until_utc)
                    and _overlap(a.known_from_utc, a.known_until_utc,
                                 b.known_from_utc, b.known_until_utc)):
                raise AdmissionError("ambiguous_bitemporal_contract")


def _check_quote(q, manifest, calendar, instruments, prior_received, prior_events, row):
    if (q.local_sequence != row or prior_received is not None
            and q.received_utc < prior_received):
        raise AdmissionError("local_sequence_or_receipt_clock")
    session = calendar.get(q.session_date)
    contract = instruments.get(q.version_id)
    if not session or not contract or q.instrument_id != contract.instrument_id:
        raise AdmissionError("missing_session_or_contract_version")
    if (q.session_date != q.event_utc.astimezone(IST).date()
            or not session.open_utc <= q.event_utc <= q.received_utc < session.close_utc
            or not manifest.event_start_utc <= q.event_utc < manifest.event_end_utc
            or q.received_utc > manifest.receipt_cutoff_utc
            or (prior := prior_events.get(q.instrument_id)) is not None and q.event_utc < prior):
        raise AdmissionError("point_in_time_clock_or_exchange_session")
    if (not contract.valid_from_utc <= q.event_utc
            or not contract.known_from_utc <= q.received_utc < min(
                contract.last_trade_utc, contract.expiry_utc, contract.valid_until_utc)
            or contract.known_until_utc is not None
            and q.received_utc >= contract.known_until_utc):
        raise AdmissionError("inactive_or_unknown_contract_version")
    delay = (q.received_utc - q.event_utc) // MICROSECOND
    reasons = []
    if delay > MAX_DELAY_US:
        reasons.append("delayed_receipt")
    if q.bid_ticks is None or q.ask_ticks is None:
        reasons.append("missing_book_side")
    elif q.bid_ticks >= q.ask_ticks:
        reasons.append("locked_or_crossed")
    if min(q.bid_units or 0, q.ask_units or 0) < contract.lot_units:
        reasons.append("less_than_one_lot_displayed")
    return reasons, delay


def _source_blockers(manifest):
    if manifest.classification == "synthetic-fixture":
        return []
    blockers = ["permissions_not_independently_verified", "no_real_source_admitted"]
    if manifest.provider == "fyers":
        blockers.append("fyers_scope_restriction")
    if manifest.provider == "nse-order-trade":
        blockers.append("exchange_archive_not_client_receipts")
    if manifest.receipt_clock != "observed-client":
        blockers.append("no_observed_client_receipts")
    return blockers


def verify(root: Path):
    if str(root).startswith(("//", "\\\\")) or root.is_symlink() or not root.is_dir():
        raise AdmissionError("expected_local_directory")
    raw = _metadata(root / "manifest.json", 64 * 1024)
    manifest = _decode(raw, TypeAdapter(Manifest), "invalid_manifest")
    if manifest.provider == "fyers":
        try:
            require_research_rights()
        except ValueError:
            return {
                "policy": POLICY, "manifest_sha256": sha256(raw).hexdigest(),
                "classification": manifest.classification, "content_verified": False,
                "permissions_verified": False, "source_blockers": _source_blockers(manifest),
                "status": "blocked", "market_research": "blocked", "execution": "disabled",
                "signal": "NO SIGNAL",
            }
        raise AdmissionError("provider_policy_requires_revision")
    calendar_rows = _decode(_metadata(root / "calendar.json", MAX_META_BYTES,
                                     manifest.inputs.calendar), Calendar, "invalid_calendar")
    contract_rows = _decode(_metadata(root / "instruments.json", MAX_META_BYTES,
                                     manifest.inputs.instruments), Master, "invalid_master")
    calendar = {s.session_date: s for s in calendar_rows}
    instruments = {c.version_id(): c for c in contract_rows}
    if (len(calendar) != len(calendar_rows) or len(instruments) != len(contract_rows)
            or any(s.source_sha256 != manifest.source_calendar_sha256 or not _overlap(
                s.open_utc, s.close_utc, manifest.event_start_utc, manifest.event_end_utc)
                for s in calendar_rows)
            or any(c.source_sha256 != manifest.source_master_sha256 for c in contract_rows)):
        raise AdmissionError("inconsistent_calendar_or_master_identity")
    _check_aliases(contract_rows)
    adapter = TypeAdapter(Quote)
    sha, consumed, count, usable, max_delay = sha256(), 0, 0, 0, 0
    problems, sessions_seen, prior_events = Counter(), set(), {}
    prior_received = None
    with _read_file(root / "quotes.ndjson") as stream:
        while (line := stream.readline(MAX_LINE_BYTES + 1)):
            consumed += len(line)
            count += 1
            if (len(line) > MAX_LINE_BYTES or consumed > manifest.inputs.quotes.bytes
                    or count > manifest.quote_count):
                raise AdmissionError("quote_stream_exceeds_bounds")
            sha.update(line)
            q = _decode(line, adapter, "invalid_quote_row")
            reasons, delay = _check_quote(q, manifest, calendar, instruments, prior_received,
                                          prior_events, count)
            problems.update(reasons)
            usable += not reasons
            max_delay = max(max_delay, delay)
            prior_received = q.received_utc
            prior_events[q.instrument_id] = q.event_utc
            sessions_seen.add(q.session_date)
    if (consumed != manifest.inputs.quotes.bytes or sha.hexdigest() != manifest.inputs.quotes.sha256
            or count != manifest.quote_count):
        raise AdmissionError("quote_stream_identity_mismatch")
    if sessions_seen != set(calendar):
        raise AdmissionError("declared_session_has_no_receipts")
    source_blockers = _source_blockers(manifest)
    return {
        "policy": POLICY,
        "manifest_sha256": sha256(raw).hexdigest(),
        "classification": manifest.classification,
        "content_verified": True,  # Local file identities and typed invariants only.
        "permissions_verified": False,
        "quote_rows": count,
        "structurally_eligible_rows": usable,
        "session_count": len(sessions_seen),
        "max_receipt_delay_us": max_delay,
        "max_allowed_receipt_delay_us": MAX_DELAY_US,
        "quality_blocker_counts": dict(sorted(problems.items())),
        "source_blockers": source_blockers,
        "status": "fixture-pass" if not source_blockers and usable == count else "blocked",
        "market_research": "blocked",
        "execution": "disabled",
        "signal": "NO SIGNAL",
    }


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        report = verify(args.directory)
    except AdmissionError as exc:
        print(json.dumps({"policy": POLICY, "status": "rejected", "reason": str(exc),
                          "market_research": "blocked", "execution": "disabled", "signal": "NO SIGNAL"}))
        return 2
    except OSError:
        print(json.dumps({"policy": POLICY, "status": "rejected", "reason": "local_io_unavailable",
                          "market_research": "blocked", "execution": "disabled", "signal": "NO SIGNAL"}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "fixture-pass" else 3


if __name__ == "__main__":
    raise SystemExit(main())
