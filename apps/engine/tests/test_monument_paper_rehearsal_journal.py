from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import decisions as d, paper_rehearsal as p, paper_rehearsal_journal as j, snapshots, tape


@pytest.fixture(scope="module")
def artifacts(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("journal-source"))
    anchor = snapshots.publish(store, SyntheticChain(), "weekly", "fresh")
    contract = next(x.instrument.contract for x in anchor.chain.legs
                    if x.instrument.strike == 25000 and x.instrument.side == "CE")
    t = tape.create(store, tape.Request(anchor=anchor.id, contract=contract, latency="regular"))
    issue = d.create(store, d.Request(tape=t.id, minute=30))
    review = d.review(store, issue.id, d.Reveal(tape=t.id))
    ask = Decimal(str(issue.issue.legs[0].quote.ask))
    registration = p.register(issue, "CE", 10_000_000, 10_000_000, float(ask + 10))
    return (p.plan_drill(registration, issue, "exit_bid_recovers"), review)


def altered(plan, review, window):
    # Remove an observation from exactly one window without inventing a fill.
    entry, exit_ = p.drill_windows(plan.body.issue.issue)
    rows = list(review.review.receipts[0])
    target = entry if window == "entry" else exit_
    i = next(i for i, row in enumerate(rows) if target <= row.event <= target + d.WINDOW)
    rows.pop(i)
    changed = d.score(review.issue, (tuple(rows), review.review.receipts[1]))
    return d.Package(id=d.key(d.REVIEW, changed), issue=review.issue, review=changed)


def test_idempotent_registration_rejects_alias_and_competing_risk_terms(tmp_path, artifacts):
    plan, _ = artifacts
    journal = j.Journal(tmp_path / "offline.db")
    issued = journal.register("first", plan)
    assert issued == journal.register("first", plan)
    assert issued["body"]["status"] == "entry_pending"
    with pytest.raises(ValueError, match="already bound"):
        journal.register("same-plan-new-key", plan)
    registration = plan.body.registration.body
    new = p.register(plan.body.issue, registration.side, 20_000_000, 10_000_000, registration.entry_limit)
    changed = p.plan_drill(new, plan.body.issue, plan.body.scenario)
    with pytest.raises(ValueError, match="already bound"):
        journal.register("first", changed)
    with pytest.raises(ValueError, match="already bound"):
        journal.register("competing-assumptions", changed)
    assert len(journal.export("first")["body"]["steps"]) == 1


def test_phase_recovery_retries_and_prefix_isolation(tmp_path, artifacts):
    plan, review = artifacts
    file = tmp_path / "offline.db"
    issued = j.Journal(file).register("demo", plan)
    with pytest.raises(ValueError, match="entry checkpoint"):
        j.Journal(file).advance("demo", "exit", review)
    entered = j.Journal(file).advance("demo", "entry", review)
    assert entered["body"]["previous_checkpoint"] == issued["id"]
    assert entered["body"]["status"] == "exit_pending"
    assert j.Journal(file).advance("demo", "entry", altered(plan, review, "exit")) == entered
    with pytest.raises(ValueError, match="committed phase"):
        j.Journal(file).advance("demo", "entry", altered(plan, review, "entry"))
    with pytest.raises(ValueError, match="Resume checkpoint"):
        j.Journal(file).advance("demo", "exit", altered(plan, review, "entry"))
    closed = j.Journal(file).advance("demo", "exit", review)
    assert closed["body"]["status"] == "closed" and j.Journal(file).status("demo") == closed
    assert closed == j.Journal(file).advance("demo", "exit", review)
    assert entered == j.Journal(file).advance("demo", "entry", review)
    assert len(closed["body"]["events"]) == 2
    bundle = j.Journal(file).export("demo")
    assert len(bundle["body"]["steps"]) == 3
    archived = bundle["body"]["steps"][1]["evidence"]
    assert archived["review"]["outcomes"][0]["exit"] is None
    assert all(q["received"] < closed["body"]["cutoff"] for side in archived["review"]["receipts"] for q in side)
    assert j.verify_bundle(bundle) == closed


def test_two_concurrent_advances_return_one_checkpoint(tmp_path, artifacts):
    plan, review = artifacts
    file = tmp_path / "offline.db"
    j.Journal(file).register("racing", plan)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(j.Journal(file).advance, "racing", "entry", review) for _ in range(2)]
    first, second = (job.result() for job in jobs)
    assert first == second and len(first["body"]["events"]) == 1
    with sqlite3.connect(file) as con:
        assert con.execute("SELECT COUNT(*) FROM rehearsal_steps").fetchone()[0] == 2


def test_foreign_database_and_read_only_verification(tmp_path, artifacts):
    plan, _ = artifacts
    other = tmp_path / "equity.db"
    with sqlite3.connect(other) as con:
        con.execute("CREATE TABLE accounts(id)")
    contents = other.read_bytes()
    with pytest.raises(ValueError, match="not the supported"):
        j.Journal(other).register("must-not-write", plan)
    assert other.read_bytes() == contents
    own = tmp_path / "verified.db"
    journal = j.Journal(own)
    journal.register("read", plan)
    contents = own.read_bytes()
    journal.status("read")
    journal.export("read")
    assert own.read_bytes() == contents


def test_corrupted_store_and_rehashed_bundle_fail_closed(tmp_path, artifacts):
    plan, review = artifacts
    file = tmp_path / "offline.db"
    journal = j.Journal(file)
    journal.register("integrity", plan)
    journal.advance("integrity", "entry", review)
    bundle = journal.export("integrity")
    packet = bundle["body"]["steps"][1]["checkpoint"]
    packet["body"]["ending_cash_paise"] += 1
    packet["id"] = digest(packet["body"])
    bundle["id"] = digest(bundle["body"])
    with pytest.raises(ValueError, match="matches frozen replay"):
        j.verify_bundle(bundle)
    with pytest.raises(ValueError, match="accounting does not reconcile"):
        j.accounting_check(plan, packet)
    with sqlite3.connect(file) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE rehearsal_steps SET checkpoint='{}' WHERE stage=1")
        db.execute("DROP TRIGGER rehearsal_steps_no_update")
        db.execute("UPDATE rehearsal_steps SET checkpoint=?, checkpoint_id=? WHERE stage=1",
                   (canonical(packet), packet["id"]))
    with pytest.raises(ValueError, match="matches frozen replay"):
        journal.export("integrity")


def test_cli_restart_after_uncommitted_write_and_exact_export(tmp_path, artifacts):
    plan, review = artifacts
    engine = Path(j.__file__).resolve().parents[1]
    file, plan_file, review_file, export_file = (tmp_path / n for n in
                                                ("offline.db", "plan.json", "review.json", "export.json"))
    plan_file.write_text(canonical(plan.model_dump(mode="json")), encoding="utf8")
    review_file.write_text(canonical(review.model_dump(mode="json")), encoding="utf8")
    args = ["--db", str(file), "--intent", "power-interrupted"]

    def cli(action, *tail):
        return subprocess.check_output([sys.executable, "-B", "-m", "monument.paper_rehearsal_journal",
                                        action, *args, *map(str, tail)], cwd=engine)

    cli("register", plan_file)
    entry = cli("advance", "--stage", "entry", review_file)
    injector = """
import os
from pathlib import Path
import sys
from monument import decisions as d, paper_rehearsal_journal as journal
actual = journal.Journal._write_checkpoint
def uncommitted(*args):
    actual(*args)
    os._exit(79)
journal.Journal._write_checkpoint = staticmethod(uncommitted)
journal.Journal(sys.argv[1]).advance('power-interrupted', 'exit', d.verify(Path(sys.argv[2]).read_bytes()))
"""
    child = subprocess.run([sys.executable, "-B", "-c", injector, str(file), str(review_file)],
                           cwd=engine, check=False)
    assert child.returncode == 79
    assert cli("status") == entry
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT count(*) FROM rehearsal_steps").fetchone()[0] == 2
    first = cli("advance", "--stage", "exit", review_file)
    assert first == cli("advance", "--stage", "exit", review_file) == cli("status")
    final = json.loads(first)["body"]
    assert final["status"] == "closed" and [f["quote_sequence"] for f in final["events"]] == [242, 364]
    assert final["execution"] == "disabled" and final["realized_pnl_paise"] == -4000
    export_file.write_bytes(cli("export"))
    verified = subprocess.check_output([sys.executable, "-B", "-m", "monument.paper_rehearsal_journal",
                                        "verify", str(export_file)], cwd=engine)
    assert json.loads(verified)["verified"]
    assert cli("export") == export_file.read_bytes()
    record = canonical(json.loads(export_file.read_bytes())).encode()
    windows = tmp_path / "windows-export.json"
    windows.write_bytes(record + b"\r\n")
    assert j.verify_export(windows)["id"] == json.loads(verified)["id"]
    windows.write_bytes(record + b"\r\n\r\n")
    with pytest.raises(ValueError, match="Noncanonical"):
        j.verify_export(windows)


def test_unpriced_exit_survives_reopen_without_invented_cash_or_fill(tmp_path, artifacts):
    original, review = artifacts
    plan = p.plan_drill(original.body.registration, original.body.issue, "exit_quote_stale")
    file = tmp_path / "stale.db"
    j.Journal(file).register("stale-exit", plan)
    then = j.Journal(file).advance("stale-exit", "entry", review)
    terminal = j.Journal(file).advance("stale-exit", "exit", review)
    assert j.Journal(file).status("stale-exit") == terminal
    body = terminal["body"]
    assert body["status"] == "open_unpriced" and body["realized_pnl_paise"] is None
    assert body["events"] == then["body"]["events"] and body["open_lots"] == 1
    assert body["reserved_paise"] == d.FEE_PAISE and body["gross_capital_at_risk_paise"] == 906_000
    assert j.verify_bundle(j.Journal(file).export("stale-exit")) == terminal


def test_browser_view_replays_bundle_and_keeps_unpriced_proceeds_unknown(tmp_path, artifacts):
    from monument import rehearsal_view

    recovered, review = artifacts
    plan = p.plan_drill(recovered.body.registration, recovered.body.issue, "exit_bid_lost")
    journal = j.Journal(tmp_path / "viewer.sqlite")
    journal.register("viewer", plan)
    issued = rehearsal_view.verify_view(canonical(journal.export("viewer")).encode())
    assert issued.execution == "disabled" and issued.signal == "NO SIGNAL"
    assert issued.phases[0].status == "entry_pending" and not issued.phases[0].events
    journal.advance("viewer", "entry", review)
    journal.advance("viewer", "exit", review)
    bundle = journal.export("viewer")
    viewed = rehearsal_view.verify_view(canonical(bundle).encode() + b"\r\n")
    assert [v.status for v in viewed.phases] == ["entry_pending", "exit_pending", "open_unpriced"]
    assert viewed.phases[-1].open_lots == 1 and viewed.phases[-1].realized_pnl_paise is None
    assert viewed.phases[-1].events[0].type == "paper-entry"
    assert all(q.source_received <= viewed.phases[1].cutoff for q in viewed.phases[1].receipts)
    bundle["body"]["steps"][-1]["checkpoint"]["body"]["realized_pnl_paise"] = 0
    bundle["id"] = digest(bundle["body"])
    with pytest.raises(ValueError):
        rehearsal_view.verify_view(canonical(bundle).encode())
    with pytest.raises(ValueError):
        rehearsal_view.verify_view(b" " * (j.MAX_BUNDLE_BYTES + 1))


def test_browser_view_keeps_limit_decline_without_a_fill(tmp_path, artifacts):
    from monument import rehearsal_view

    recovered, review = artifacts
    issue = recovered.body.issue
    ask = issue.issue.legs[1].quote.ask
    assert review.review.outcomes[1].entry.ask > ask
    registration = p.register(issue, "PE", 10_000_000, 10_000_000, ask)
    plan = p.plan_drill(registration, issue, "baseline")
    journal = j.Journal(tmp_path / "limit-viewer.sqlite")
    journal.register("limit", plan)
    journal.advance("limit", "entry", review)
    viewed = rehearsal_view.verify_view(canonical(journal.export("limit")).encode())
    end = viewed.phases[-1]
    assert end.status == "entry_limit_exceeded" and end.open_lots == 0 and end.events == []
    assert end.reserved_paise == 0 and end.ending_cash_paise == viewed.starting_cash_paise
