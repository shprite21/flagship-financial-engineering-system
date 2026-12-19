"""Durable local journal for synthetic one-lot rehearsals. Never routes orders."""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re
import sqlite3

from evidence.storage import canonical, digest
from monument import decisions as d, paper_rehearsal as p

PROTOCOL = "monument-rehearsal-journal-v1"
APPLICATION_ID = 0x4653524A
SCHEMA_VERSION = 1
MAX_BUNDLE_BYTES = 512_000
INTENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", re.ASCII)
DDL = (
    """CREATE TABLE rehearsal_intents(
       intent TEXT PRIMARY KEY, scope TEXT NOT NULL UNIQUE, plan_id TEXT NOT NULL UNIQUE,
       plan TEXT NOT NULL)""",
    """CREATE TABLE rehearsal_steps(
       intent TEXT NOT NULL REFERENCES rehearsal_intents(intent),
       stage INTEGER NOT NULL CHECK(stage BETWEEN 0 AND 2),
       checkpoint_id TEXT NOT NULL, checkpoint TEXT NOT NULL, evidence TEXT,
       PRIMARY KEY(intent, stage),
       CHECK((stage=0 AND evidence IS NULL) OR (stage>0 AND evidence IS NOT NULL)))""",
    *tuple(f"""CREATE TRIGGER {table}_no_{verb.lower()} BEFORE {verb} ON {table}
               BEGIN SELECT RAISE(ABORT,'immutable rehearsal journal'); END"""
           for table in ("rehearsal_intents", "rehearsal_steps") for verb in ("UPDATE", "DELETE")),
)


def intent_key(name):
    if not isinstance(name, str) or INTENT.fullmatch(name) is None:
        raise ValueError("Use a 1–64 character local intent key containing letters, numbers, dots, dashes or underscores")
    return name


def scope_key(plan):
    registration = plan.body.registration.body
    return digest([registration.issue_id, registration.side, plan.body.scenario])


def parse_record(raw):
    body = json.loads(raw)
    if canonical(body) != raw:
        raise ValueError("Noncanonical journal record")
    return body


def phase_evidence(plan, stage, review):
    """Archive only observed information through the requested phase cutoff."""
    verified = d.verify(canonical(review.model_dump(mode="json")).encode())
    issue = plan.body.issue.issue
    if verified.review is None or verified.issue != issue:
        raise ValueError("The review must match the immutable registered issue")
    first, last = p.drill_windows(issue)
    cutoff = (first if stage == "entry" else last) + d.WINDOW
    rows = tuple(tuple(sorted((q for q in side if q.received <= cutoff),
                              key=lambda q: (q.received, q.sequence)))
                 for side in verified.review.receipts)
    result = d.score(issue, rows)
    return d.Package(id=d.key(d.REVIEW, result), issue=issue, review=result)


def accounting_check(plan, record):
    """Independently reconstruct cash, risk, position, and fill chain in integer paise."""
    terms = plan.body.registration.body
    pocket = terms.starting_cash_paise
    units = terms.lot * terms.multiplier
    previous = plan.body.registration.id
    clock = terms.cutoff
    count = 0
    body = record["body"]
    if digest(body) != record["id"] or body["execution"] != "disabled" or body["signal"] != "NO SIGNAL":
        raise ValueError("Checkpoint identity or offline execution guard differs")
    cutoff = datetime.fromisoformat(body["cutoff"])
    for i, event in enumerate(body["events"], 1):
        expected = (("paper-entry", 1), ("paper-exit", -1))
        now = datetime.fromisoformat(event["clock"])
        if (i > 2 or event["sequence"] != i or not clock < now <= cutoff or event["previous"] != previous
                or (event["type"], event["signed_lots"]) != expected[i-1]
                or event["fee_paise"] != terms.fee_paise_per_side):
            raise ValueError("Event order, clock, fee, or chain differs")
        check = {key: value for key, value in event.items() if key != "event_id"}
        check["clock"] = now.isoformat()
        if digest(check) != event["event_id"]:
            raise ValueError("Event identity differs")
        premium = Decimal(str(event["premium"]))
        if not premium.is_finite() or premium <= 0 or (i == 1 and premium > Decimal(str(terms.entry_limit))):
            raise ValueError("Simulated fill premium is invalid")
        notional = int((premium * units * 100).to_integral_value(rounding=ROUND_HALF_UP))
        pocket -= event["signed_lots"] * notional + event["fee_paise"]
        count += event["signed_lots"]
        if pocket < 0 or pocket != event["cash_after_paise"]:
            raise ValueError("Cash does not reconcile at fill")
        previous, clock = event["event_id"], now
    if body["status"] == "entry_pending":
        reserve, capital = (terms.cost_reservation_paise,) * 2
    elif count:
        reserve = terms.fee_paise_per_side
        capital = terms.starting_cash_paise - pocket + reserve
    else:
        reserve = capital = 0
    realized = None if count or body["stage"] == "issue" else pocket - terms.starting_cash_paise
    if ((pocket, count, reserve, capital, realized) !=
        (body["ending_cash_paise"], body["open_lots"], body["reserved_paise"],
         body["gross_capital_at_risk_paise"], body["realized_pnl_paise"])
        or reserve > pocket or capital > terms.max_loss_paise):
        raise ValueError("Checkpoint accounting does not reconcile")


def verify_bundle(bundle):
    body = bundle["body"]
    if (set(bundle) != {"id", "body"} or set(body) != {"protocol", "intent", "plan", "steps"}
            or body["protocol"] != PROTOCOL or digest(body) != bundle["id"]):
        raise ValueError("Journal export identity differs")
    intent_key(body["intent"])
    plan = p.DrillPacket.model_validate_json(canonical(body["plan"]))
    steps = body["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= len(p.STAGES):
        raise ValueError("Invalid journal stage count")
    checkpoint = None
    for i, item in enumerate(steps):
        stage = p.STAGES[i]
        if set(item) != {"evidence", "checkpoint"}:
            raise ValueError("Invalid journal phase record")
        evidence = item["evidence"]
        if (i == 0) != (evidence is None):
            raise ValueError("Issue phase must not contain review evidence")
        package = None if evidence is None else d.verify(canonical(evidence).encode())
        if package is not None and canonical(phase_evidence(plan, stage, package).model_dump(mode="json")) != canonical(evidence):
            raise ValueError("Stored review includes revised or out-of-window material")
        rebuilt = p.advance_drill(plan, stage, package, resume=checkpoint)
        if rebuilt != item["checkpoint"]:
            raise ValueError("Checkpoint no longer matches frozen replay")
        accounting_check(plan, rebuilt)
        checkpoint = rebuilt
    return checkpoint


class Journal:
    def __init__(self, file):
        self.file = Path(file).resolve()

    @contextmanager
    def transaction(self, *, write=False, initialize=False):
        if initialize and not write:
            raise ValueError("Initialization requires a write transaction")
        mode = "rwc" if initialize else "rw" if write else "ro"
        with_connection = self.file.as_uri() + "?mode=" + mode
        db = sqlite3.connect(with_connection, uri=True, isolation_level=None, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            app = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if initialize and (app, version) == (0, 0) and not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchone():
                for statement in DDL:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            elif (app, version) != (APPLICATION_ID, SCHEMA_VERSION):
                raise ValueError("This SQLite file is not the supported offline rehearsal journal")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _write_checkpoint(db, name, stage, checkpoint, evidence):
        db.execute("INSERT INTO rehearsal_steps VALUES(?,?,?,?,?)",
                   (name, stage, checkpoint["id"], canonical(checkpoint),
                    None if evidence is None else canonical(evidence)))

    @staticmethod
    def _bundle(db, name):
        found = db.execute("SELECT * FROM rehearsal_intents WHERE intent=?", (name,)).fetchone()
        if found is None:
            raise ValueError("Rehearsal intent was not registered")
        plan = parse_record(found["plan"])
        parsed = p.DrillPacket.model_validate_json(canonical(plan))
        if found["plan_id"] != parsed.id or found["scope"] != scope_key(parsed):
            raise ValueError("Stored rehearsal identity differs")
        steps = []
        for step in db.execute("SELECT * FROM rehearsal_steps WHERE intent=? ORDER BY stage", (name,)):
            checkpoint = parse_record(step["checkpoint"])
            if len(steps) != step["stage"] or checkpoint["id"] != step["checkpoint_id"]:
                raise ValueError("Stored rehearsal stage or checkpoint identity differs")
            steps.append(dict(checkpoint=checkpoint,
                              evidence=None if step["evidence"] is None else parse_record(step["evidence"])))
        body = dict(protocol=PROTOCOL, intent=name, plan=plan, steps=steps)
        return dict(id=digest(body), body=body)

    def register(self, name, plan):
        name = intent_key(name)
        stage = p.advance_drill(plan, "issue")
        accounting_check(plan, stage)
        with self.transaction(write=True, initialize=True) as db:
            existing = db.execute("SELECT * FROM rehearsal_intents WHERE intent=? OR scope=? OR plan_id=?",
                                  (name, scope_key(plan), plan.id)).fetchall()
            if existing:
                if (len(existing) != 1 or existing[0]["intent"] != name or
                        existing[0]["plan"] != canonical(plan.model_dump(mode="json"))):
                    raise ValueError("Intent key or simulated issue/side/scenario is already bound to another registration")
                bundle = self._bundle(db, name)
                verify_bundle(bundle)
                return bundle["body"]["steps"][0]["checkpoint"]
            db.execute("INSERT INTO rehearsal_intents VALUES(?,?,?,?)",
                       (name, scope_key(plan), plan.id, canonical(plan.model_dump(mode="json"))))
            self._write_checkpoint(db, name, 0, stage, None)
            return stage

    def advance(self, name, stage, review):
        name = intent_key(name)
        if stage not in ("entry", "exit"):
            raise ValueError("Advance requires entry or exit; register creates issue")
        at = p.STAGES.index(stage)
        with self.transaction(write=True) as db:
            bundle = self._bundle(db, name)
            latest = verify_bundle(bundle)
            body = bundle["body"]
            plan = p.DrillPacket.model_validate_json(canonical(body["plan"]))
            evidence = phase_evidence(plan, stage, review)
            source = evidence.model_dump(mode="json")
            steps = body["steps"]
            if at < len(steps):
                if steps[at]["evidence"] != source:
                    raise ValueError("A committed phase cannot be revised")
                return steps[at]["checkpoint"]
            if at != len(steps):
                raise ValueError("An entry checkpoint must commit before exit")
            step = p.advance_drill(plan, stage, evidence, resume=latest)
            accounting_check(plan, step)
            self._write_checkpoint(db, name, at, step, source)
            return step

    def export(self, name):
        name = intent_key(name)
        with self.transaction() as db:
            bundle = self._bundle(db, name)
            verify_bundle(bundle)
            return bundle

    def status(self, name):
        bundle = self.export(name)
        return bundle["body"]["steps"][-1]["checkpoint"]


def verify_export(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        raise ValueError("Oversized journal export")
    # Accept at most one CLI record terminator, including Windows stdout.
    record = raw[:-2] if raw.endswith(b"\r\n") else raw.removesuffix(b"\n")
    bundle = parse_record(record.decode("utf8"))
    latest = verify_bundle(bundle)
    return dict(id=bundle["id"], verified=True, latest_checkpoint=latest["id"],
                stage=latest["body"]["stage"], execution="disabled", signal="NO SIGNAL")


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("register", "advance", "status", "export"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--db", type=Path, required=True)
        cmd.add_argument("--intent", required=True)
        if action == "register":
            cmd.add_argument("plan", type=Path)
        if action == "advance":
            cmd.add_argument("--stage", choices=("entry", "exit"), required=True)
            cmd.add_argument("review", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("bundle", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "verify":
            result = verify_export(args.bundle)
        else:
            journal = Journal(args.db)
            if args.action == "register":
                result = journal.register(args.intent, p.load_model(args.plan, p.DrillPacket))
            elif args.action == "advance":
                result = journal.advance(args.intent, args.stage, d.verify(p.load(args.review)))
            else:
                result = getattr(journal, args.action)(args.intent)
        print(canonical(result))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
