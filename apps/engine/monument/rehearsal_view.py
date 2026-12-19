"""Read-only projection of a replay-verified synthetic rehearsal journal."""
import json
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Identifier, Instant, Record
from evidence.json_cli import remove_record_terminator
from monument import paper_rehearsal as rehearsal, paper_rehearsal_journal as journal


class Receipt(Record):
    window: Literal["entry", "exit"]
    sequence: int = Field(ge=0)
    event: Instant
    source_received: Instant
    simulated_received: Instant | None
    fault: str | None
    passes_book_checks: bool
    quote_rejections: list[str]


class Phase(Record):
    id: Digest
    stage: Literal["issue", "entry", "exit"]
    status: Literal["entry_pending", "entry_expired", "entry_limit_exceeded", "exit_pending", "open_unpriced", "closed"]
    cutoff: Instant
    source_prefix_sha256: Digest
    open_lots: Literal[0, 1]
    ending_cash_paise: int = Field(ge=0)
    reserved_paise: int = Field(ge=0)
    gross_capital_at_risk_paise: int = Field(ge=0)
    realized_pnl_paise: int | None
    events: list[rehearsal.Event] = Field(max_length=2)
    receipts: list[Receipt] = Field(max_length=64)


class View(Record):
    id: Digest
    plan_id: Digest
    issue_id: Digest
    source: Digest
    classification: Literal["synthetic-offline-paper"] = "synthetic-offline-paper"
    verified: Literal[True] = True
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    scenario: rehearsal.DrillScenario
    contract: Identifier
    contract_version: Digest
    side: Literal["CE", "PE"]
    strike: float = Field(gt=0)
    expiry: Instant
    lot: int = Field(gt=0)
    multiplier: int = Field(gt=0)
    starting_cash_paise: int = Field(gt=0)
    max_loss_paise: int = Field(gt=0)
    fee_paise_per_side: int = Field(ge=0)
    entry_limit: float = Field(gt=0)
    phases: list[Phase] = Field(min_length=1, max_length=3)


def verify_view(raw: bytes) -> View:
    """Use the exact CLI replay and accounting verifier before exposing a view."""
    if len(raw) > journal.MAX_BUNDLE_BYTES:
        raise ValueError("Oversized rehearsal bundle")
    bundle = journal.parse_record(remove_record_terminator(raw).decode("utf8"))
    journal.verify_bundle(bundle)
    body = bundle["body"]
    plan = rehearsal.DrillPacket.model_validate_json(json.dumps(body["plan"]))
    registration = plan.body.registration.body
    instrument = next(leg.instrument for leg in plan.body.issue.issue.terms.legs
                      if leg.instrument.side == registration.side)
    fields = set(Phase.model_fields) - {"id"}
    phases = [
        dict(id=step["checkpoint"]["id"], **{key: step["checkpoint"]["body"][key] for key in fields})
        for step in body["steps"]
    ]
    return View.model_validate_json(json.dumps(dict(
        id=bundle["id"], plan_id=plan.id, issue_id=registration.issue_id, source=plan.body.source,
        scenario=plan.body.scenario, contract=instrument.contract, contract_version=registration.contract_version,
        side=registration.side, strike=instrument.strike, expiry=instrument.expiry.isoformat(), lot=registration.lot,
        multiplier=registration.multiplier, starting_cash_paise=registration.starting_cash_paise,
        max_loss_paise=registration.max_loss_paise, fee_paise_per_side=registration.fee_paise_per_side,
        entry_limit=registration.entry_limit, phases=phases,
    )))
