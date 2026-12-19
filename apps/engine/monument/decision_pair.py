"""Verify a frozen issue and optional outcome against a supplied synthetic tape offline."""
import argparse
import json
from pathlib import Path

from monument import decisions, tape


def replay(issue: bytes, chart: bytes, review: bytes | None = None):
    if len(chart) > 2_000_000 or max(len(issue), len(review or b"")) > 128_000:
        raise ValueError("Oversized replay input")
    frozen = decisions.verify(issue)
    saved = tape.replay(chart)
    if frozen.review is not None or decisions.observed_issue(saved.body, frozen.issue.minute) != frozen.issue:
        raise ValueError("Issue does not match the observed prefix")
    result = {"verified": True, "tape": saved.id, "id": frozen.id, "minute": frozen.issue.minute,
              "signal": frozen.issue.signal, "execution": frozen.issue.execution, "review": None}
    if review is not None:
        outcome = decisions.verify(review)
        if (outcome.issue != frozen.issue or outcome.review is None or outcome.review.issue_id != frozen.id
                or decisions.observed_review(frozen.issue, saved.body) != outcome.review):
            raise ValueError("Review does not match the issue and tape windows")
        result["review"] = outcome.id
    return result


def read(path, limit):
    with path.open("rb") as stream:
        return stream.read(limit + 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("issue", type=Path)
    parser.add_argument("tape", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    try:
        proof = replay(read(args.issue, 128_000), read(args.tape, 2_000_000),
                       read(args.review, 128_000) if args.review else None)
    except (OSError, ValueError):
        parser.error("Invalid or incompatible decision, tape or review")
    print(json.dumps(proof, sort_keys=True))
