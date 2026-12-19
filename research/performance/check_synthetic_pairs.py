"""Synthetic positive and negative controls for the archived 4ae0f8b study."""
import csv
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "research/engine-improvements/cointegration"))
import study

study.optuna.logging.set_verbosity(study.optuna.logging.WARNING)
days = pd.bdate_range("2025-02-03", periods=630).strftime("%Y-%m-%d").tolist()


def run(folder, seed, phi):
    rng = np.random.default_rng(seed)
    common = rng.normal(0, .015, (630, 3)).cumsum(axis=0)
    spread = rng.normal(0, .012, (630, 3))
    for t in range(1, len(days)):
        spread[t] += phi * spread[t-1]
    prices = 100 * np.exp(np.stack([common + spread/2, common - spread/2], axis=2).reshape(630, 6))

    def write(name, selection):
        path = folder / name
        with path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["date", *study.ASSETS])
            for day, row in zip(days[selection], prices[selection], strict=True):
                writer.writerow([day, *row])
        return path

    dev = write("dev.csv", slice(504))
    calendar = folder / "dates.json"
    calendar.write_text(json.dumps(days[504:]))
    frozen = folder / "freeze.json"
    frozen.write_bytes(study.encoded(study.freeze(dev, calendar, f"artificial phi={phi} seed={seed}", "synthetic")))
    digest = study.digest(frozen.read_bytes())
    result = study.score(frozen, digest, dev, write("test.csv", slice(504, None)))
    row = dict(seed=seed, phi=phi, active=result["candidate"] is not None, freeze=digest)
    for cost in study.COSTS:
        for policy in ("optimized", "fixed"):
            metrics = result["comparisons"].get(cost, {}).get(policy, {}).get("metrics", {})
            row[cost + "_" + policy] = metrics.get("total_return", 0.)
            row[cost + "_" + policy + "_episodes"] = metrics.get("completed_episodes", 0)
    return row


with TemporaryDirectory() as tmp:
    writer = None
    for coefficient in (.8, 1.):
        for index in range(20):
            record = run(Path(tmp), index, coefficient)
            if writer is None:
                writer = csv.DictWriter(sys.stdout, fieldnames=list(record), lineterminator="\n")
                writer.writeheader()
            writer.writerow(record)
            sys.stdout.flush()
