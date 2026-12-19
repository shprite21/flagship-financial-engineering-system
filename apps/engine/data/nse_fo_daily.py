"""Offline, purpose-scoped local NSE UDiFF F&O final report import for NIFTY."""

import argparse
import csv
from datetime import date, datetime, timedelta, timezone
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
from typing import Annotated, Literal
from zipfile import BadZipFile, ZipFile, ZipInfo

from pydantic import Field, TypeAdapter, model_validator

from data.index_chain import Digest, Instant, Record
from data.nse_fo import HEADER, amount, quantity, report_name
from evidence.storage import canonical, digest

KIND = "nse_fo_daily_v1"
MAX_BYTES = 64_000_000
MAX_FILE_ROWS = 1_000_000
MAX_NIFTY_ROWS = 50_000
MAX_PACKAGE = 24_000_000
IST = timezone(timedelta(hours=5, minutes=30))
FIXTURE_DAY = date(2026, 12, 17)
CHECKOUT = Path(__file__).resolve().parents[3]
Purpose = Literal["retrospective-research", "retrospective-backtest"]
Classification = Literal["synthetic-fixture", "private-retrospective"]
FileKind = Literal["zip", "csv"]
Paise = Annotated[int, Field(ge=0, le=10**14)]
Count = Annotated[int, Field(ge=0, le=10**15 - 1)]


class ImportDenied(ValueError):
    """Fixed, redacted local rejection code."""


class Receipt(Record):
    archive: Digest
    archive_bytes: int = Field(gt=0, le=MAX_BYTES)
    file_kind: FileKind
    session: date
    received: Instant
    publication: Instant | None = None
    classification: Classification
    rights: Digest | None = None

    @model_validator(mode="after")
    def scope(self):
        if (self.classification == "synthetic-fixture") != (self.rights is None):
            raise ValueError("The receipt must bind the appropriate rights scope")
        if self.received.astimezone(IST).date() < self.session or (
                self.publication is not None and
                (self.publication.astimezone(IST).date() < self.session
                 or self.publication > self.received)):
            raise ValueError("Receipt and publication chronology")
        return self


class RightsRecord(Record):
    """Summary of a human-reviewed written grant. The code cannot issue or authenticate it."""

    version: int = Field(strict=True, ge=1, le=1)
    product: Literal["NSE-FO-UDIFF-FINAL"]
    source: Literal["nse-written-agreement", "authorized-vendor-written-agreement"]
    agreement_sha256: Digest
    reviewed_utc: Instant
    use_from_utc: Instant
    use_until_utc: Instant
    retain_until_utc: Instant
    first_session: date
    last_session: date
    purposes: tuple[Purpose, ...] = Field(min_length=1, max_length=2)
    private_local_retention: bool = Field(strict=True)
    private_local_normalization: bool = Field(strict=True)
    share_or_redistribute: bool = Field(strict=True)

    @model_validator(mode="after")
    def scope(self):
        if (not self.private_local_retention or not self.private_local_normalization
                or self.share_or_redistribute or self.use_from_utc >= self.use_until_utc
                or self.retain_until_utc <= self.use_from_utc
                or self.reviewed_utc >= min(self.use_until_utc, self.retain_until_utc)
                or self.first_session > self.last_session
                or tuple(sorted(set(self.purposes))) != self.purposes):
            raise ValueError("Invalid written scope")
        return self

    def id(self):
        return digest({"kind": KIND + ":written-rights-review", "body": self.model_dump(mode="json")})


class DailyBar(Record):
    contract_id: Digest
    instrument_version: Digest
    token: int = Field(gt=0, le=10**15 - 1)
    kind: Literal["IDO", "IDF"]
    expiry: date
    listed_expiry: date
    side: Literal["CE", "PE"] | None
    strike_paise: Paise | None
    lot: int = Field(gt=0, le=10**6)
    open_paise: Paise | None
    high_paise: Paise | None
    low_paise: Paise | None
    close_paise: Paise | None
    last_paise: Paise | None
    settlement_paise: Paise | None
    underlying_paise: Annotated[int, Field(gt=0, le=10**14)]
    volume: Count
    open_interest: Count
    oi_change: int = Field(ge=-(10**15 - 1), le=10**15 - 1)
    trades: Count | None

    @model_validator(mode="after")
    def quantities_and_book(self):
        if (self.kind == "IDO") != (self.side is not None and bool(self.strike_paise)) or (
                self.kind == "IDF" and (self.side is not None or self.strike_paise is not None)):
            raise ValueError("Inconsistent option or future terms")
        if self.open_interest < self.oi_change or (not self.volume and self.trades):
            raise ValueError("Inconsistent volume or OI")
        if self.volume and (
                None in (self.open_paise, self.high_paise, self.low_paise, self.close_paise)
                or not 0 < self.low_paise <= min(self.open_paise, self.close_paise)
                <= max(self.open_paise, self.close_paise) <= self.high_paise):
            raise ValueError("Invalid traded OHLC")
        return self


def terms_id(kind, listed_expiry, expiry, strike_paise, side, lot):
    return digest([KIND, "NSE-FO", "NIFTY", kind, str(listed_expiry), str(expiry),
                   strike_paise, side, lot])


def version_id(contract_id, archive, session, token):
    return digest([KIND, contract_id, archive, str(session), token])


def parser_identity():
    # Accept this exact implementation plus the shared UDiFF schema/decimal helpers.
    return digest({name: digest(Path(__file__).with_name(name).read_bytes())
                   for name in ("nse_fo_daily.py", "nse_fo.py")})


INSTALLED = parser_identity()


class DailyArchive(Record):
    schema_version: int = Field(default=1, strict=True, ge=1, le=1)
    provider: Literal["NSE-FO"] = "NSE-FO"
    underlying: Literal["NIFTY"] = "NIFTY"
    execution: Literal["disabled"] = "disabled"
    shared_export: Literal[False] = False
    classification: Classification
    session: date
    received: Instant
    publication: Instant | None
    archive: Digest
    receipt: Digest
    rights: Digest | None
    allowed_purposes: tuple[Purpose, ...] = Field(min_length=1, max_length=2)
    parser_sha256: Digest
    rows: tuple[DailyBar, ...] = Field(min_length=1, max_length=MAX_NIFTY_ROWS)

    @model_validator(mode="after")
    def lineage(self):
        if (self.classification == "synthetic-fixture") != (self.rights is None) or (
                self.received.astimezone(IST).date() < self.session
                or self.publication is not None and (
                    self.publication > self.received or self.publication.astimezone(IST).date()
                    < self.session)
                or tuple(sorted(set(self.allowed_purposes))) != self.allowed_purposes
                or len({r.underlying_paise for r in self.rows}) != 1
                or not any(r.kind == "IDO" for r in self.rows)):
            raise ValueError("Invalid archive scope or report underlying")
        tokens, issued = set(), set()
        for row in self.rows:
            terms = terms_id(row.kind, row.listed_expiry, row.expiry, row.strike_paise, row.side, row.lot)
            distinct = (row.kind, row.expiry, row.strike_paise, row.side)
            if (terms != row.contract_id
                    or row.instrument_version != version_id(terms, self.archive, self.session, row.token)
                    or row.expiry < self.session or row.token in tokens or distinct in issued):
                raise ValueError("Invalid or ambiguous dated identity")
            tokens.add(row.token)
            issued.add(distinct)
        if tuple(sorted(tokens)) != tuple(r.token for r in self.rows):
            raise ValueError("Noncanonical row order")
        return self


class Package(Record):
    id: Digest
    body: DailyArchive


def _unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON member")
        out[key] = value
    return out


def _read_local(path, limit):
    if str(path).startswith(("//", "\\\\")) or path.is_symlink() or not path.is_file():
        raise ImportDenied("expected_regular_local_file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise ImportDenied("file_size_outside_limit")
    return raw


def _read_record(path, model):
    raw = _read_local(path, 64 * 1024)
    try:
        json.loads(raw, object_pairs_hook=_unique)
        return model.model_validate_json(raw)
    except (ValueError, RecursionError):
        raise ImportDenied("invalid_local_record") from None


def load_receipt(path):
    return _read_record(path, Receipt)


def _outside_checkout(path):
    if (CHECKOUT / "AGENTS.md").is_file() and path.resolve().is_relative_to(CHECKOUT):
        raise ImportDenied("private_files_must_stay_outside_project_checkout")


def _private_rights(receipt, rights_file, approved_rights_id, as_of):
    if rights_file is None or approved_rights_id is None or as_of is None:
        raise ImportDenied("written_use_retention_pin_required")
    _outside_checkout(rights_file)
    grant = _read_record(rights_file, RightsRecord)
    # The caller must have independently reviewed the written authorization.
    # A structured record alone is not, and cannot be promoted into, permission.
    now = datetime.now(timezone.utc)
    try:
        as_of = TypeAdapter(Instant).validate_python(as_of)
    except ValueError:
        raise ImportDenied("explicit_utc_use_cutoff_required") from None
    if (grant.id() != receipt.rights or grant.id() != approved_rights_id
            or not grant.first_session <= receipt.session <= grant.last_session
            or not grant.use_from_utc <= receipt.received < grant.use_until_utc
            or not max(grant.reviewed_utc, receipt.received) <= as_of <= now
            or not grant.use_from_utc <= now < min(grant.use_until_utc, grant.retain_until_utc)):
        raise ImportDenied("written_scope_or_receipt_outside_authorized_bounds")
    return grant


def _amount_paise(raw):
    if raw == "":
        return None
    value = amount(raw) * 100
    if value != value.to_integral_value():
        raise ImportDenied("sub_paise_or_invalid_price")
    return int(value)


def _csv_rows(binary, receipt):
    with TextIOWrapper(binary, encoding="utf-8-sig", newline="") as text:
        reader = csv.reader(text, strict=True)
        if next(reader, None) != HEADER:
            raise ImportDenied("unsupported_udiff_header")
        rows = []
        for count, fields in enumerate(reader, 1):
            if count > MAX_FILE_ROWS or len(fields) != len(HEADER):
                raise ImportDenied("report_row_shape_or_count")
            if fields[7] != "NIFTY":
                continue
            if len(rows) >= MAX_NIFTY_ROWS:
                raise ImportDenied("nifty_row_count_limit")
            row = dict(zip(HEADER, fields))
            if fields[:4] != [str(receipt.session), str(receipt.session), "FO", "NSE"] or row["SsnId"] != "F1":
                raise ImportDenied("report_session_source_or_scope")
            expiry = date.fromisoformat(row["FininstrmActlXpryDt"])
            listed = date.fromisoformat(row["XpryDt"])
            if str(expiry) != row["FininstrmActlXpryDt"] or str(listed) != row["XpryDt"]:
                raise ImportDenied("ambiguous_expiry_format")
            token, lot = quantity(row["FinInstrmId"]), quantity(row["NewBrdLotQty"])
            kind = row["FinInstrmTp"]
            side, strike = row["OptnTp"] or None, _amount_paise(row["StrkPric"])
            cid = terms_id(kind, listed, expiry, strike, side, lot)
            rows.append(DailyBar(
                contract_id=cid, instrument_version=version_id(cid, receipt.archive, receipt.session, token),
                token=token, kind=kind, expiry=expiry, listed_expiry=listed, side=side,
                strike_paise=strike, lot=lot, open_paise=_amount_paise(row["OpnPric"]),
                high_paise=_amount_paise(row["HghPric"]), low_paise=_amount_paise(row["LwPric"]),
                close_paise=_amount_paise(row["ClsPric"]), last_paise=_amount_paise(row["LastPric"]),
                settlement_paise=_amount_paise(row["SttlmPric"]),
                underlying_paise=_amount_paise(row["UndrlygPric"]), volume=quantity(row["TtlTradgVol"]),
                trades=quantity(row["TtlNbOfTxsExctd"]) if row["TtlNbOfTxsExctd"] else None,
                open_interest=quantity(row["OpnIntrst"]), oi_change=quantity(row["ChngInOpnIntrst"], signed=True),
            ))
        return tuple(sorted(rows, key=lambda item: item.token))


def _normalize(raw, receipt, grant):
    if parser_identity() != INSTALLED:
        raise ImportDenied("normalizer_changed")
    if len(raw) != receipt.archive_bytes or digest(raw) != receipt.archive:
        raise ImportDenied("archive_receipt_size_or_digest_mismatch")
    try:
        if receipt.file_kind == "zip":
            with ZipFile(BytesIO(raw)) as zipped:
                filename = report_name(receipt.session)
                if (zipped.namelist() != [filename] or zipped.getinfo(filename).file_size > MAX_BYTES
                        or zipped.getinfo(filename).flag_bits & 1):
                    raise ImportDenied("unexpected_udiff_archive_member")
                with zipped.open(filename) as binary:
                    rows = _csv_rows(binary, receipt)
        else:
            rows = _csv_rows(BytesIO(raw), receipt)
        return DailyArchive(
            classification=receipt.classification, session=receipt.session, received=receipt.received,
            publication=receipt.publication, archive=receipt.archive,
            receipt=digest(receipt.model_dump(mode="json")), rights=receipt.rights,
            allowed_purposes=(grant.purposes if grant else
                              ("retrospective-backtest", "retrospective-research")),
            parser_sha256=INSTALLED, rows=rows,
        )
    except ImportDenied:
        raise
    except (BadZipFile, csv.Error, ValueError, LookupError, OSError, RuntimeError):
        raise ImportDenied("invalid_udiff_report_or_dated_identity") from None


def fixture_files(session=FIXTURE_DAY, *, file_kind="zip"):
    """Deterministic invented prices and terms in the actual F&O CSV layout."""
    expiry = date(session.year + (session.month == 12), session.month % 12 + 1, 15)
    definitions = (
        ("101", "IDO", "25000", "CE", "95.00", "110.00", "92.00", "100.05", "100.00", "35", "300", "5"),
        ("102", "IDO", "25000", "PE", "85.00", "98.00", "79.50", "90.00", "89.95", "25", "200", "-3"),
        ("103", "IDF", "", "", "25070.00", "25140.00", "24990.00", "25100.00", "25099.00", "54", "650", "8"),
        ("104", "IDO", "25200", "CE", "0", "0", "0", "1.00", "", "0", "100", "0"),
    )
    lines = [",".join(HEADER)]
    for token, kind, strike, side, op, hi, lo, close, last, vol, oi, change in definitions:
        row = {"TradDt": str(session), "BizDt": str(session), "Sgmt": "FO", "Src": "NSE",
               "FinInstrmTp": kind, "FinInstrmId": token, "TckrSymb": "NIFTY",
               "XpryDt": str(expiry), "FininstrmActlXpryDt": str(expiry),
               "StrkPric": strike, "OptnTp": side, "OpnPric": op, "HghPric": hi, "LwPric": lo,
               "ClsPric": close, "LastPric": last, "UndrlygPric": "25050.00",
               "SttlmPric": "0" if token == "104" else close, "OpnIntrst": oi,
               "ChngInOpnIntrst": change, "TtlTradgVol": vol,
               "TtlNbOfTxsExctd": "0" if vol == "0" else "3", "SsnId": "F1", "NewBrdLotQty": "65"}
        lines.append(",".join(row.get(column, "") for column in HEADER))
    raw = ("\n".join(lines) + "\n").encode()
    if file_kind == "zip":
        file = BytesIO()
        with ZipFile(file, "w") as zipped:
            explicitly_dated = ZipInfo(report_name(session), date_time=(1980, 1, 1, 0, 0, 0))
            explicitly_dated.create_system = 0
            explicitly_dated.external_attr = 32
            zipped.writestr(explicitly_dated, raw)
        raw = file.getvalue()
    receipt = Receipt(
        archive=digest(raw), archive_bytes=len(raw), file_kind=file_kind, session=session,
        received=datetime.combine(session, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=12),
        classification="synthetic-fixture",
    )
    return raw, receipt


def inspect_archive(local_file: Path, receipt: Receipt, rights_file: Path | None = None, *,
                    approved_rights_id: str | None = None, as_of: datetime | None = None):
    grant = None
    if receipt.classification == "synthetic-fixture":
        _, exact = fixture_files(receipt.session, file_kind=receipt.file_kind)
        if receipt != exact:
            raise ImportDenied("not_the_exact_synthetic_fixture")
    else:
        grant = _private_rights(receipt, rights_file, approved_rights_id, as_of)
        _outside_checkout(local_file)
    raw = _read_local(local_file, receipt.archive_bytes)
    return _normalize(raw, receipt, grant)


def export_archive(archive):
    body = archive.model_dump(mode="json")
    return canonical({"id": digest({"kind": KIND, "body": body}), "body": body}).encode()


def checked_export(raw: bytes):
    """Check local immutable envelope and terms. Not independent source or rights verification."""
    if not 0 < len(raw) <= MAX_PACKAGE:
        raise ImportDenied("normalized_package_size")
    try:
        item = Package.model_validate_json(raw)
    except ValueError:
        raise ImportDenied("invalid_normalized_package") from None
    if item.body.parser_sha256 != INSTALLED or export_archive(item.body) != raw:
        raise ImportDenied("normalized_package_identity")
    if item.body.classification == "synthetic-fixture":
        for kind in ("zip", "csv"):
            fixture, receipt = fixture_files(item.body.session, file_kind=kind)
            if receipt.archive == item.body.archive and _normalize(fixture, receipt, None) == item.body:
                return item.body
        raise ImportDenied("not_the_exact_synthetic_fixture")
    return item.body


def replay_export(raw: bytes, local_file: Path, receipt: Receipt, rights_file: Path | None = None, *,
                  approved_rights_id: str | None = None, as_of: datetime | None = None):
    expected = inspect_archive(local_file, receipt, rights_file,
                               approved_rights_id=approved_rights_id, as_of=as_of)
    if export_archive(expected) != raw:
        raise ImportDenied("normalized_report_differs_from_source")
    return expected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("local_file", type=Path)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--rights", type=Path)
    parser.add_argument("--approved-rights-id")
    parser.add_argument("--as-of")
    parser.add_argument("--private-export", type=Path)
    args = parser.parse_args(argv)
    try:
        at = TypeAdapter(Instant).validate_json(json.dumps(args.as_of)) if args.as_of else None
        report = inspect_archive(args.local_file, load_receipt(args.receipt), args.rights,
                                 approved_rights_id=args.approved_rights_id, as_of=at)
        if args.private_export is not None:
            # Never echo rows to stdout. The caller controls access to this local destination.
            if str(args.private_export).startswith(("//", "\\\\")) or args.private_export.is_symlink():
                raise ImportDenied("expected_private_local_destination")
            if report.classification == "private-retrospective":
                _outside_checkout(args.private_export)
            with args.private_export.open("xb") as stream:
                stream.write(export_archive(report))
        print(json.dumps({
            "status": "normalized", "classification": report.classification,
            "session": str(report.session), "received": report.received.isoformat(),
            "options": sum(r.kind == "IDO" for r in report.rows), "futures": sum(r.kind == "IDF" for r in report.rows),
            "zero_volume": sum(not r.volume for r in report.rows), "execution": "disabled",
            "shared_export": False,
        }, sort_keys=True))
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "blocked", "execution": "disabled",
                          "reason": str(exc) if isinstance(exc, ImportDenied) else "invalid_local_input"}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
