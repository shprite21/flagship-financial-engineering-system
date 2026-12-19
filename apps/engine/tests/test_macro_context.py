"""Independently check macro clocks, formation, and six-pillar replay."""
from datetime import timedelta
import json
from statistics import mean, stdev
import subprocess
import sys

import pytest

from evidence.storage import canonical, digest
from qresearch import macro_context as macro

T = macro.ANCHOR
MINUTE = timedelta(minutes=1)


def at(delta, archive=None):
    view = macro.as_of(archive or macro.fixture(), T+delta)
    return {row.pillar: row for row in view.pillars}


def with_event(archive, target, change):
    items = tuple(change(e) if e.id == target else e for e in archive.events)
    return macro.Archive(series=archive.series, events=items)


def test_all_six_pillars_and_delayed_receipt_exact_boundary():
    walls = at(20*MINUTE)
    assert tuple(walls) == macro.PILLARS
    assert [c.status for c in walls.values()] == [
        "released", "awaiting_release", "released", "cancelled", "awaiting_release", "stale",
    ]
    assert walls["monetary_policy"].first.value == 2.5
    assert walls["yield_curve"].latest.value == 4.5
    assert walls["yield_curve"].surprise is None
    assert walls["yield_curve"].reason == "no_pre_release_expectation"
    assert walls["economic_growth"].cancellation.known == T+5*MINUTE
    assert walls["fx_and_capital_flows"].first is None
    assert walls["inflation"].first is None
    assert at(45*MINUTE-timedelta(microseconds=1))["inflation"].status == "awaiting_release"
    qualified = at(45*MINUTE)["inflation"]
    assert qualified.first.published == T
    assert qualified.first.known == T+45*MINUTE
    assert qualified.first_release_age_seconds == 2700
    assert qualified.latest_known_age_seconds == 0


def test_surprise_is_frozen_at_the_first_print_and_first_economic_age():
    days = timedelta(days=2)
    original = at(20*MINUTE)["monetary_policy"]
    prior = (.1, .3, -.2, .4, .2, -.1)
    assert original.expectation.value == 2.0  # $99 is a deliberately late false expectation.
    assert original.surprise.raw == .5
    assert original.surprise.z_score == pytest.approx((.5-mean(prior))/stdev(prior))
    assert original.surprise.training_ids == tuple(f"SIM:POLICY:{i}" for i in range(1, 7))
    before = at(days+9*MINUTE)["monetary_policy"]
    assert before.first == before.latest
    after = at(days+11*MINUTE)["monetary_policy"]
    assert after.first == original.first
    assert after.latest.value == pytest.approx(3.2)
    assert after.surprise == original.surprise
    assert after.period_age_days == original.period_age_days + 2
    assert after.first_release_age_seconds == 173460
    assert after.latest_publication_age_seconds == 660
    assert after.latest_known_age_seconds == 60


def test_earlier_origin_cannot_use_future_consensus_print_or_revision():
    archive = macro.fixture()

    def changed(event):
        return macro.Event(**{
            **event.model_dump(),
            "consensus": (event.consensus[0], event.consensus[-1].model_copy(update={"value": -777.}).model_dump()),
            "prints": (event.prints[0], event.prints[-1].model_copy(update={"value": 147.}).model_dump()),
        })

    altered = with_event(archive, "SIM:POLICY:7", changed)
    assert at(-8*timedelta(days=1), archive) == at(-8*timedelta(days=1), altered)
    assert at(20*MINUTE, archive) == at(20*MINUTE, altered)
    after = timedelta(days=2,minutes=11)
    assert at(after, archive) != at(after, altered)
    for row in at(-8*timedelta(days=1), archive).values():
        assert row.next_event is None  # The last calendar notice has not been seen.


def test_older_release_received_after_subject_origin_is_not_training():
    archive = macro.fixture()

    def late(event):
        future = T+2*timedelta(days=1)
        return macro.Event(**{**event.model_dump(), "prints": (
            event.prints[0].model_copy(update={"known": future}),
            event.prints[1].model_copy(update={"known": future+MINUTE}),
        )})

    changed = with_event(archive, "SIM:POLICY:6", late)
    now = at(20*MINUTE, changed)["monetary_policy"].surprise
    later = at(timedelta(days=3), changed)["monetary_policy"].surprise
    assert "SIM:POLICY:6" not in now.training_ids and len(now.training_ids) == 5
    assert now == later


def test_missing_or_constant_history_is_unscored():
    seed = macro.fixture()
    policy = tuple(e for e in seed.events if e.series == "SIM:POLICY")
    tiny = macro.Archive(series=(seed.series[0],), events=policy[-2:])
    too_short = at(20*MINUTE, tiny)["monetary_policy"].surprise
    assert too_short.z_score is None and too_short.reason == "insufficient_training"
    assert at(20*MINUTE, tiny)["inflation"].reason == "no_series"
    steady = tuple(macro.Event(**{
        **e.model_dump(), "prints": (e.prints[0].model_copy(update={"value": 2.25}),)
    }) for e in policy)
    pool = macro.Archive(series=tiny.series, events=steady)
    const = at(20*MINUTE, pool)["monetary_policy"].surprise
    assert const.raw == .25 and const.training_sd == 0
    assert const.z_score is None and const.reason == "constant_history"


def test_validation_rejects_duplicate_versions_and_wrong_clocks():
    with pytest.raises(ValueError, match="published"):
        macro.Print(value=1., published=T, known=T-MINUTE)
    seed = macro.fixture()
    event = seed.events[0]
    with pytest.raises(ValueError, match="Duplicate event"):
        macro.Archive(series=seed.series, events=(event, event))
    with pytest.raises(ValueError, match="Duplicate period"):
        macro.Archive(series=seed.series, events=(event, event.model_copy(update={"id": "DIFFERENT"})))
    with pytest.raises(ValueError, match="unordered"):
        macro.Event(**{**event.model_dump(), "prints": event.prints[::-1]})
    with pytest.raises(ValueError, match="Early"):
        early = macro.Print(value=1., published=event.scheduled-MINUTE, known=event.scheduled)
        macro.Event(**{**event.model_dump(), "prints": (early,)})
    with pytest.raises(ValueError, match="UTC"):
        macro.as_of(seed,T.replace(tzinfo=None))


def test_future_cancel_becomes_visible_only_at_its_known_instant():
    archive = macro.fixture()

    def cancelled(event):
        receipt = macro.Receipt(published=T-4*MINUTE, known=T-2*MINUTE)
        return macro.Event(**{**event.model_dump(), "prints": (), "cancellation": receipt})

    changed = with_event(archive, "SIM:GDP:7", cancelled)
    assert at(-3*MINUTE, changed)["economic_growth"].next_event.cancellation is None
    assert at(-2*MINUTE, changed)["economic_growth"].next_event.cancellation.known == T-2*MINUTE


def test_cli_export_fresh_replay_rejects_resealed_mutations(tmp_path):
    cmd = [sys.executable, "-B", "-m", "qresearch.macro_context"]
    args = cmd + ["--at", "2026-12-17T08:20:00Z"]
    raw = subprocess.check_output(args)
    assert raw == subprocess.check_output(args)  # No wall time or fresh contacts.
    path = tmp_path / "context.json"
    subprocess.check_call(args+["--out", str(path)])
    assert path.read_bytes() == raw
    good = json.loads(subprocess.check_output(cmd+["--replay", str(path)]))
    archive = json.loads(raw)
    assert good == {"id": archive["id"], "verified": True, "execution": "disabled"}
    assert archive["body"]["signal"] == "NO SIGNAL"
    archive["body"]["pillars"][0]["latest"]["value"] = 999.
    archive["id"] = digest({"kind": macro.KIND, "body": archive["body"]})
    path.write_bytes(canonical(archive).encode())
    denied = subprocess.run(cmd+["--replay", str(path)], capture_output=True)
    assert denied.returncode == 2 and b"do not match" in denied.stderr
