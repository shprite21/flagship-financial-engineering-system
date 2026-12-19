"""Read-only F01–F25 evidence inventory for the first daily NSE paper deployment."""

from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from data.index_chain import Digest, Instant, Record
from evidence.storage import digest

POLICY = "daily-nse-paper-evidence-v1"
ROOT = Path(__file__).resolve().parents[3]
MAX_REGISTRY = 256 * 1024
Gate = Annotated[int, Field(strict=True, ge=1, le=25)]
Mode = Literal["historical-alternative", "credentialed-data", "qualification",
               "prospective-paper", "synthetic", "offline-rehearsal"]

# These artifacts are retained research results, not provider credentials, raw prices
# or operating receipts. A changed artifact needs review and a new audit version.
HISTORICAL = {
    "protocol": ("nse-momentum/protocol.json", "6d4cc815e879b0ee85ce06066d25c6333c96e38e94a618a55064c69ad99e0e03"),
    "result": ("nse-momentum/result.json", "fad41faf00e1662e96658b80a4b08404572920fddb1b0cd9c1b8d4e76dc7c05d"),
    "parity": ("nse-momentum/parity.json", "7926ee32b719609e9ab5109c4f870d11656485a9dfbb504abf2edc75239c3d53"),
    "risk": ("nse-momentum/risk.json", "b2f1b7fcddf8cce85a98c71b1d38ab3afc90a9f99649150eb1534cee38af6d4a"),
    "disclosure": ("nse-momentum/holdout-audit.json", "119dc0462439bbe389e1f05f60755d9bd9af7e765a721e6dba55dbeb82b38d1b"),
    "nse-70": ("nse-paper-reference/result-2026-12-11.json", "338bfb892b7a35c6faf960c27ca74d2133ae4bbc59ee941b913d577467021393"),
    "nse-135": ("nse-paper-reference/warmup-result.json", "854f979b1b6ee743c69bed9bb01dd9fde11740afda5c54e109cbb702abecfad9"),
    "ledger": ("nse-paper-reference/ledger-result.json", "2f47af96889a046fade475f5be7b313122c88be1fe569c6c8b0abce182f00b19"),
}

# 1-based dependencies for accounting and artifact completeness only. Offline receipt
# collection and historical development may begin before provider rights are verified.
STEPS = (
    ("Entitled data-only provider and permitted usage", (), "credentialed-data", ()),
    ("Permitted authenticated read and renewal evidence", (1,), "credentialed-data", ()),
    ("Daily history, warm-up, actions, calendar and benchmark", (), "historical-alternative", ("result", "nse-70", "nse-135")),
    ("Normalized, reconciled and sealed dataset and universe", (3,), "historical-alternative", ("result", "nse-70", "nse-135")),
    ("Preregistered economic mandate and selected universe", (), "historical-alternative", ("protocol",)),
    ("Frozen causal signal, timing and exits", (5,), "historical-alternative", ("protocol", "parity")),
    ("Sizing, cash, caps, whole shares and no leverage", (5,), "historical-alternative", ("protocol", "parity")),
    ("Base and stressed costs, liquidity, clock and settlement", (5,), "historical-alternative", ("protocol", "result")),
    ("Independent limits, kill criteria and recovery plan", (5,), "historical-alternative", ("risk", "result")),
    ("Historical backtest, compatible benchmark and replay", (4, 6, 7, 8, 9), "historical-alternative", ("result", "parity")),
    ("Strategy Survival with unchanged attempted family", (10,), "historical-alternative", ("result",)),
    ("Recorded disclosure, independent validation and decision", (11,), "historical-alternative", ("result", "disclosure")),
    ("Approved exact qualifying version", (12,), "qualification", ()),
    ("Linked immutable prospective internal paper deployment", (13,), "prospective-paper", ()),
    ("Reconciled INR 100,000 virtual opening cash", (14,), "prospective-paper", ()),
    ("Verified publisher readiness and activation boundary", (2, 15), "prospective-paper", ()),
    ("New eligible receipts and missed-window evidence", (16,), "prospective-paper", ()),
    ("Automatic causal decision with browser closed", (17,), "prospective-paper", ()),
    ("Conditional modeled order or explicit no-order evidence", (18,), "prospective-paper", ()),
    ("Independent cash, holdings, settlement and NAV reconciliation", (19,), "prospective-paper", ()),
    ("Persistent source-to-decision-to-account journal chain", (20,), "prospective-paper", ()),
    ("Controlled publisher, gateway and runner restart", (21,), "prospective-paper", ()),
    ("Equivalent recovery without duplicate effects", (22,), "prospective-paper", ()),
    ("Matched historical vs prospective comparison and coverage", (10, 23), "prospective-paper", ()),
    ("Independent linked package and preserved evidence classes", (12, 24), "prospective-paper", ()),
)


class EvidenceError(ValueError):
    """Redacted audit error, never a provider or authorization verdict."""


class Receipt(Record):
    gate: Gate
    strategy: Digest
    dataset: Digest
    evidence_kind: Mode
    analytical_basis: Literal["nse-cash-inr"]
    recorded_utc: Instant
    origin_sha256: Digest
    prerequisites: tuple[Digest, ...] = Field(max_length=8)
    outcome: Literal["recorded", "rejected-candidate", "conditional-no-order",
                     "modeled-order-processed"] = "recorded"
    triggered_fixture_sha256: Digest | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.gate == 19:
            if self.outcome not in ("conditional-no-order", "modeled-order-processed"):
                raise ValueError("F19 requires explicit order outcome")
            if (self.outcome == "conditional-no-order") != (self.triggered_fixture_sha256 is not None):
                raise ValueError("No-order evidence must link separate triggered fixture")
            if self.triggered_fixture_sha256 == self.origin_sha256:
                raise ValueError("A no-order origin cannot double as a fill fixture")
        elif self.triggered_fixture_sha256 or self.outcome in (
                "conditional-no-order", "modeled-order-processed"):
            raise ValueError("Order outcome only allowed for F19")
        return self

    def id(self):
        return digest({"policy": POLICY, "kind": "receipt", "body": self.model_dump(mode="json")})


class Registry(Record):
    version: int = Field(strict=True, ge=1, le=1)
    strategy: Digest
    dataset: Digest
    rights_provider: Literal["fyers", "other-candidate"]
    receipts: tuple[Receipt, ...] = Field(max_length=25)


def _read(path, limit):
    if path.is_symlink() or not path.is_file():
        raise EvidenceError("expected_fixed_regular_file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise EvidenceError("invalid_evidence_size")
    return raw


def _history(root):
    values = {}
    for key, (filename, checksum) in HISTORICAL.items():
        raw = _read(root / "research" / "validation" / filename, MAX_REGISTRY)
        if sha256(raw).hexdigest() != checksum:
            raise EvidenceError("retained_artifact_digest_mismatch")
        values[key] = json.loads(raw)
    r, p, d = values["result"], values["parity"], values["disclosure"]
    n, w, l = values["nse-70"], values["nse-135"], values["ledger"]
    cost = next((row for row in r["cost_stress"] if row["multiplier"] == 3), None)
    if (r["project_id"] != p["project_id"] or r["project_id"] != d["project_id"]
            or r["trial_id"] != p["trial_id"] or r["dataset_sha256"] != d["snapshot_sha256"]
            or r["decision"]["status"] != "rejected" or r["original_mandate_eligible"] is not False
            or r["survival_summary"]["live_eligible"] is not False
            or cost is None or cost["total_return"] >= 0
            or p["weight_comparisons"] != p["decisions"] * p["symbols"]
            or n["source_receipts_sha256"] != w["recent_receipts_sha256"]
            or n["source_receipts_sha256"] != l["source_receipts_sha256"]
            or n["observed_sessions"] * 11 != n["exchange_bars"]
            or n["matching_exchange_fields"] != n["exchange_bars"] * 5
            or w["matched_fields"] != w["sessions"] * 55
            or any((r["prospective_fills"], r["prospective_observations"],
                    p["prospective_observations"], w["replay"]["forward_observations"],
                    l["forward_observations"]))):
        raise EvidenceError("retained_studies_do_not_reconcile")
    return {
        "research_candidate": r["project_id"], "research_trial": r["trial_id"],
        "candidate_decision": "rejected", "threefold_cost_return": cost["total_return"],
        "historical_weight_comparisons": p["weight_comparisons"],
        "reconciled_archive_sessions": n["observed_sessions"],
        "extended_archive_sessions": w["sessions"], "offline_ledger_prefixes": l["prefixes_checked"],
        "offline_modeled_fills": l["fill_count"],
    }


def _candidate(registry, cutoff):
    by_gate = {}
    ids = set()
    origins = set()
    for row in registry.receipts:
        if (row.strategy, row.dataset) != (registry.strategy, registry.dataset) or row.gate in by_gate:
            raise EvidenceError("candidate_or_gate_identity_mismatch")
        row_id = row.id()
        if row_id in ids or row.origin_sha256 in origins:
            raise EvidenceError("duplicate_evidence_receipt_or_origin")
        by_gate[row.gate] = row
        ids.add(row_id)
        origins.add(row.origin_sha256)
    known = {k: v for k, v in by_gate.items() if v.recorded_utc <= cutoff}
    report = {}
    for gate, row in sorted(known.items()):
        _, dependencies, purpose, _ = STEPS[gate - 1]
        available = [known[d] for d in dependencies if d in known
                     and known[d].recorded_utc <= row.recorded_utc]
        pins = tuple(r.id() for r in available)
        if pins != row.prerequisites:
            raise EvidenceError("candidate_dependency_identity_or_clock")
        status = ("metadata-present-unverified" if row.evidence_kind == purpose
                  else "wrong-evidence-class")
        if len(available) != len(dependencies):
            status = "missing-prerequisites"
        elif any(report[d]["status"] != "metadata-present-unverified" for d in dependencies):
            status = "blocked-by-prerequisite"
        if row.outcome == "rejected-candidate":
            status = "candidate-rejected"
        if registry.rights_provider == "fyers" and gate in (1, 2, 16, 17):
            status = "provider-use-restricted"
        report[gate] = {"status": status, "receipt_id": row.id(), "outcome": row.outcome,
                        "evidence_kind": row.evidence_kind}
    return report


def audit(*, root=ROOT, registry=None, cutoff=None):
    context = _history(root)
    if registry is not None and cutoff is None:
        raise EvidenceError("explicit_cutoff_required")
    local = _candidate(registry, cutoff) if registry is not None else {}
    gates = []
    for gate, (requirement, dependencies, purpose, references) in enumerate(STEPS, 1):
        gates.append({
            "id": f"F{gate:02}", "required": requirement,
            "prerequisites": [f"F{x:02}" for x in dependencies], "evidence_kind": purpose,
            "historical_alternative": list(references), "operational": "open",
            "local_evidence": local.get(gate),
        })
    return {
        "policy": POLICY, "status": "operational-acceptance-open", "live_execution": "disabled",
        "historical_alternative_steps": sum(bool(s["historical_alternative"]) for s in gates),
        "operational_steps_verified": 0, "steps_total": len(gates), "gates": gates,
        "historical_context": context,
        "candidate_local_receipt_steps": len(local),
        "retained_artifacts": {k: {"path": p, "sha256": h} for k, (p, h) in HISTORICAL.items()},
    }


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k] = v
    return result


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--through-utc")
    args = parser.parse_args(argv)
    if bool(args.registry) != bool(args.through_utc):
        parser.error("--registry and --through-utc are required together")
    try:
        registry, cutoff = None, None
        if args.registry:
            if str(args.registry).startswith(("//", "\\\\")):
                raise EvidenceError("expected_local_registry")
            data = _read(args.registry, MAX_REGISTRY)
            json.loads(data, object_pairs_hook=_unique)
            registry = Registry.model_validate_json(data)
            cutoff = TypeAdapter(Instant).validate_json(json.dumps(args.through_utc))
        result = audit(registry=registry, cutoff=cutoff)
    except (ValueError, OSError, KeyError, RecursionError) as exc:
        result = {"policy": POLICY, "status": "rejected", "live_execution": "disabled",
                  "reason": str(exc) if isinstance(exc, EvidenceError) else "invalid_local_input"}
        print(json.dumps(result, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True))
    # Successful audit completion is not an operational acceptance.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
