"""Independent score invariants and a complete Monument export/CLI round trip."""
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import log
from pathlib import Path
import subprocess
import sys

import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import canonical, digest
from monument import forecast, forecasts, snapshots, tape

FILE = Path(__file__).resolve().parents[3] / "research" / "validation" / "monument_probability_quality.py"
SPEC = spec_from_file_location("monument_probability_quality", FILE)
quality = module_from_spec(SPEC)
SPEC.loader.exec_module(quality)


@lru_cache
def path():
    body = snapshots.compute(SyntheticChain().snapshot("weekly", "fresh"))
    anchor = snapshots.Package(id=forecasts.key_for(snapshots.KIND, body), body=body)
    return tape.compute(anchor, tape.Request(anchor=anchor.id, contract="NIFTY-20261218-25000-CE", latency="delayed"))


def artifact(minute=30, gap=False, advance=60):
    route = path()
    req = forecasts.Request(tape=forecasts.key_for(tape.KIND, route), minute=minute, gap=gap)
    book = forecasts.freeze(req, route.request, "weekly", "fresh", route.series.minutes[:minute])
    summary = None if advance is None else forecasts.evaluate(
        book, advance, route.model, route.series.minutes[:minute+advance])
    key = forecasts.key_for(forecasts.BOOK, book) if summary is None else forecasts.key_for(forecasts.REVIEW, summary)
    return canonical(forecasts.Export(id=key, book=book, review=summary).model_dump(mode="json")).encode()


def test_independent_categorical_scores_and_reliability_edges():
    outcome = quality.score((.5,.25,.25), "down")
    assert outcome == pytest.approx((.375, log(2), False))
    wrong = quality.score((1.,0.,0.), "up")
    assert wrong[0] == pytest.approx(2)
    assert wrong[1] == pytest.approx(-log(quality.LOG_FLOOR))
    assert wrong[2]
    arm = quality.summarize("known", [((0.,0.,1.), "up"), ((.9,.1,0.), "flat")])
    assert arm["reliability"]["up"][-1] == dict(low=.9, high=1., count=1,
                                               mean_probability=1., event_rate=1.)
    assert arm["reliability"]["flat"][1]["event_rate"] == 1.
    assert arm["reliability"]["down"][3]["mean_probability"] is None
    for bad in ((.3,.3,.3), (1.1,0.,0.), (float("nan"),1.,0.)):
        with pytest.raises(ValueError):
            quality.score(bad, "flat")


def test_warmup_control_immutable_across_reveal_and_later_closes():
    original = forecasts.replay(artifact())
    book = original.book
    mutation = tuple(c.model_copy(update=dict(spot=c.spot*2)) for c in book.closes[20:])
    assert quality.control(book.closes, 5) == quality.control(book.closes[:20] + mutation, 5)
    earlier = quality.audit(artifact(30, False, 0))["body"]["horizons"]
    later = quality.audit(artifact(30, False, 60))["body"]["horizons"]
    for left, right in zip(earlier, later, strict=True):
        assert left["chronological_control"] == right["chronological_control"]
        assert left["issued"] == right["issued"] == 10
        assert left["scored"] + left["pending"] + left["missing_targets"] == left["issued"]
        assert right["scored"] == 10 and not right["pending"]
        assert right["disjoint_return_windows"] == (2 if right["horizon"] == 5 else 1)
    assert later[0]["chronological_control"]["complete_windows"] == 15
    assert later[0]["chronological_control"]["probabilities"] is not None
    assert all(x["chronological_control"]["probabilities"] is None for x in later[1:])
    assert earlier[-1]["arms"][0]["brier"] is None


def test_missing_book_and_missing_target_are_separate():
    gap = quality.audit(artifact(60, True, 0))["body"]["horizons"][0]
    assert gap["withheld"]["missing_close"] > 0
    assert gap["chronological_control"]["missing_windows"] > 0
    assert gap["candidate_origins"] == gap["issued"] + sum(gap["withheld"].values())
    sample = forecasts.replay(artifact(30, False, 0))
    route = path()
    bars = list(route.series.minutes[:35])
    bars[31] = bars[31].model_copy(update={"spot": None})
    review = forecasts.evaluate(sample.book, 5, route.model, tuple(bars))
    stats = quality.horizon_report(sample.book, review, 5)
    assert stats["missing_targets"] > 0
    assert stats["scored"] + stats["pending"] + stats["missing_targets"] == stats["issued"]


def test_recomputed_review_cli_and_tamper_rejection(tmp_path):
    raw = artifact()
    full = quality.audit(raw)
    matches = forecasts.replay(raw).review.matches
    for hz in full["body"]["horizons"]:
        scores = [m.losses[0].brier for m in matches if m.horizon == hz["horizon"]]
        uniform = next(a for a in hz["arms"] if a["model"] == "uniform")
        assert uniform["brier"] == pytest.approx(2 / 3)
        assert uniform["floored_log_loss"] == pytest.approx(log(3))
        assert hz["arms"][0]["brier"] == pytest.approx(sum(scores) / len(scores))
        assert sum(b["count"] for b in uniform["reliability"]["down"]) == len(scores)
    assert full["id"] == digest(dict(kind="monument_probability_quality_v1", body=full["body"]))
    report = tmp_path / "review.json"
    report.write_bytes(raw)
    cp = subprocess.run([sys.executable, "-B", str(FILE), str(report)], check=True, capture_output=True)
    assert json.loads(cp.stdout) == full

    bad = json.loads(raw)
    bad["review"]["matches"][0]["direction"] = "flat" if matches[0].direction != "flat" else "down"
    bad["id"] = digest(dict(kind=forecasts.REVIEW, body=bad["review"]))
    with pytest.raises(ValueError, match="differs"):
        quality.audit(canonical(bad).encode())
    with pytest.raises(ValueError, match="not the frozen forecast book"):
        quality.audit(artifact(advance=None))
