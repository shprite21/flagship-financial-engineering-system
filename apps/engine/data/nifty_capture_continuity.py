"""Read-only as-of audit of one NIFTY capture channel and sequence epoch."""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from data.index_chain import Digest, Identifier, Instant, Record
from evidence.storage import digest

POLICY = "nifty-capture-continuity-v1"
MAX_ENTRIES = 50_000
MAX_LINE = 8192
MAX_METADATA = 65536
Sequence = Annotated[int, Field(ge=0, le=2**63 - 1)]


class ContinuityError(ValueError):
    """Fixed, redacted error codes; never echo private record text."""


class Scope(Record):
    version: int = Field(strict=True, ge=1, le=1)
    market: Literal["NSE-FO:NIFTY50-OPTIONS"]
    classification: Literal["synthetic-fixture", "prospective-private"]
    provider: Literal["synthetic-v1", "fyers", "upstox", "other-candidate"]
    channel: Identifier
    epoch: Identifier
    # No claim that a real provider exposes this numbering convention.
    sequence_mode: Literal["contiguous-packet-sequence"]
    normalized_manifest_sha256: Digest
    capture_metadata_sha256: Digest

    @model_validator(mode="after")
    def fixture_scope(self):
        if (self.provider == "synthetic-v1") != (self.classification == "synthetic-fixture"):
            raise ValueError("Fixture scope mismatch")
        return self


class Boundary(Record):
    scope_id: Digest
    first: Sequence
    last: Sequence
    known_utc: Instant
    # Digest of separate boundary evidence, not of the normalized quote bundle.
    evidence_sha256: Digest

    @model_validator(mode="after")
    def ordered(self):
        if self.first > self.last:
            raise ValueError("Invalid sequence boundary")
        return self


class Link(Record):
    kind: Literal["connect", "disconnect"]
    recorded_utc: Instant


class Packet(Record):
    kind: Literal["packet"]
    recorded_utc: Instant
    exchange_utc: Instant
    sequence: Sequence
    payload_sha256: Digest
    delivery: Literal["observed", "repair"]

    @model_validator(mode="after")
    def not_early(self):
        if self.exchange_utc > self.recorded_utc:
            raise ValueError("Exchange time after local receipt")
        return self


class Entry(Record):
    ordinal: int = Field(ge=1, le=MAX_ENTRIES)
    previous: Digest
    event: Annotated[Link | Packet, Field(discriminator="kind")]


def scope_id(scope):
    return digest({"kind": POLICY + ":scope", "body": scope.model_dump(mode="json")})


def witness_id(boundary):
    return digest({"kind": POLICY + ":boundary", "body": boundary.model_dump(mode="json")})


def entry_id(entry):
    return digest({"kind": POLICY + ":entry", "body": entry.model_dump(mode="json")})


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate JSON member")
        result[k] = v
    return result


def _decode(raw, adapter, code):
    try:
        json.loads(raw, object_pairs_hook=_unique)
        return adapter.validate_json(raw)
    except (ValueError, RecursionError):
        raise ContinuityError(code) from None


def _open(path):
    if path.is_symlink() or not path.is_file():
        raise ContinuityError("expected_fixed_regular_file")
    return path.open("rb")


def _small(path, schema):
    with _open(path) as stream:
        raw = stream.read(MAX_METADATA + 1)
    if not 0 < len(raw) <= MAX_METADATA:
        raise ContinuityError("bad_metadata_size")
    return _decode(raw, TypeAdapter(schema), "bad_metadata_schema")


@dataclass
class _Prefix:
    connected: bool = False
    connections: int = 0
    observed: dict = field(default_factory=dict)
    conflicts: set = field(default_factory=set)
    duplicates: int = 0
    out_of_order: int = 0
    repairs: int = 0
    high: int | None = None

    def apply(self, event):
        if isinstance(event, Link):
            self.connected = event.kind == "connect"
            self.connections += self.connected
            return
        key = event.sequence
        if key in self.observed:
            first = self.observed[key]
            same = ((event.payload_sha256, event.exchange_utc) ==
                    (first.payload_sha256, first.exchange_utc))
            self.duplicates += same
            if not same:
                self.conflicts.add(key)
            # Never replace the first receipt or erase a conflict.
            return
        self.out_of_order += self.high is not None and key < self.high
        self.repairs += event.delivery == "repair"
        self.observed[key] = event
        self.high = key if self.high is None else max(self.high, key)


def _missing(first, last, accepted):
    # No allocation proportional to the declared sequence span.
    cursor = first
    ranges = []
    count = 0
    for seq in accepted:
        if seq > cursor:
            ranges.append([cursor, seq - 1])
            count += seq - cursor
        cursor = seq + 1
    if cursor <= last:
        ranges.append([cursor, last])
        count += last + 1 - cursor
    return count, ranges


def _timeline(stream, genesis, cutoff, expected_head):
    adapter = TypeAdapter(Entry)
    prefix = _Prefix()
    chain = prefix_head = genesis
    at = None
    ordinal = visible = 0
    connected = False
    while (line := stream.readline(MAX_LINE + 1)):
        ordinal += 1
        if ordinal > MAX_ENTRIES or len(line) > MAX_LINE:
            raise ContinuityError("capture_archive_limit")
        row = _decode(line, adapter, "bad_archive_entry")
        event = row.event
        if (row.ordinal != ordinal or row.previous != chain
                or at is not None and event.recorded_utc < at):
            raise ContinuityError("archive_order_or_chain")
        if isinstance(event, Link):
            now = event.kind == "connect"
            if now == connected:
                raise ContinuityError("invalid_connection_transition")
            connected = now
        elif not connected:
            raise ContinuityError("receipt_without_connection")
        at = event.recorded_utc
        chain = entry_id(row)
        if at <= cutoff:
            prefix.apply(event)
            prefix_head, visible = chain, ordinal
    if ordinal == 0 or chain != expected_head:
        raise ContinuityError("archive_head_mismatch")
    return prefix, prefix_head, visible


def audit(directory: Path, *, cutoff, expected_head, expected_witness=None):
    if str(directory).startswith(("//", "\\\\")) or directory.is_symlink() or not directory.is_dir():
        raise ContinuityError("expected_local_directory")
    # Validate programmatic callers too, not only argparse.
    try:
        cutoff = TypeAdapter(Instant).validate_python(cutoff)
        expected_head = TypeAdapter(Digest).validate_python(expected_head)
        if expected_witness is not None:
            expected_witness = TypeAdapter(Digest).validate_python(expected_witness)
    except ValueError:
        raise ContinuityError("bad_audit_arguments") from None
    scope = _small(directory / "scope.json", Scope)
    if scope.provider == "fyers":
        # No interpretation or opening of an archive in this restricted scope.
        return _blocked("fyers_scope_restriction")
    genesis = scope_id(scope)
    boundary = None
    if expected_witness is not None:
        checked = _small(directory / "boundary.json", Boundary)
        if (checked.scope_id != genesis or witness_id(checked) != expected_witness
                or checked.evidence_sha256 in {scope.normalized_manifest_sha256,
                                              scope.capture_metadata_sha256}):
            raise ContinuityError("unmatched_or_reused_boundary_evidence")
        if checked.known_utc <= cutoff:
            boundary = checked
    with _open(directory / "receipts.ndjson") as stream:
        prefix, prefix_head, visible = _timeline(stream, genesis, cutoff, expected_head)
    reasons = []
    if scope.classification != "synthetic-fixture":
        reasons.append("prospective_authorization_unverified")
    if not prefix.connected:
        reasons.append("no_connected_prefix")
    if prefix.conflicts:
        reasons.append("conflicting_retransmission")
    if prefix.repairs:
        reasons.append("includes_first_seen_repairs")
    if prefix.out_of_order:
        reasons.append("out_of_order_arrivals")
    if prefix.connections > 1:
        reasons.append("reconnect_observed")
    coverage, count, ranges, outside = "unknown", None, [], None
    if boundary is None:
        reasons.append("no_pinned_boundary_known_at_cutoff")
    else:
        accepted = sorted(z for z in prefix.observed if boundary.first <= z <= boundary.last)
        outside = len(prefix.observed) - len(accepted)
        count, ranges = _missing(boundary.first, boundary.last, accepted)
        coverage = "gap" if count else "range-covered"
        if count:
            reasons.append("missing_sequences")
        if outside:
            reasons.append("outside_witnessed_range")
    return {
        "policy": POLICY, "status": "fixture-contiguous" if not reasons else "blocked",
        "classification": scope.classification, "integrity_scope": "caller-pinned-local-artifacts",
        "cutoff_utc": cutoff.isoformat(), "scope_id": genesis, "prefix_head": prefix_head,
        "visible_entries": visible, "coverage": coverage,
        "witness": witness_id(boundary) if boundary else None,
        "missing_sequences": count, "missing_ranges": ranges[:128],
        "missing_ranges_omitted": max(0, len(ranges) - 128),
        "outside_witnessed_range": outside, "unique_packets": len(prefix.observed),
        "exact_duplicates": prefix.duplicates, "conflicts": len(prefix.conflicts),
        "out_of_order_packets": prefix.out_of_order, "first_seen_repairs": prefix.repairs,
        "connections": prefix.connections, "blockers": reasons,
        "market_research": "blocked", "execution": "disabled", "signal": "NO SIGNAL",
    }


def _blocked(reason):
    return {"policy": POLICY, "status": "blocked", "blockers": [reason],
            "market_research": "blocked", "execution": "disabled", "signal": "NO SIGNAL"}


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--through-utc", required=True)
    parser.add_argument("--archive-head", required=True)
    parser.add_argument("--boundary-id")
    args = parser.parse_args(argv)
    try:
        result = audit(args.directory, cutoff=TypeAdapter(Instant).validate_json(
            json.dumps(args.through_utc)), expected_head=args.archive_head,
            expected_witness=args.boundary_id)
    except (ValueError, OSError) as exc:
        result = _blocked(str(exc) if isinstance(exc, ContinuityError) else "invalid_local_input")
        result["status"] = "rejected"
        print(json.dumps(result, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "fixture-contiguous" else 3


if __name__ == "__main__":
    raise SystemExit(main())
