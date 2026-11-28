"""Verify derived historical results offline with the Python standard library."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, stdev


def verify(directory):
    summary = json.loads((directory/"summary.json").read_text())
    for name, expected in summary["artifact_sha256"].items():
        if hashlib.sha256((directory/name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Result bytes changed in {name}")
    def check(observed, expected, label):
        if not math.isclose(observed, expected, abs_tol=1e-9, rel_tol=1e-10):
            raise ValueError(f"{label} recomputed as {observed}, recorded as {expected}")
    def read(name):
        with (directory/name).open(newline="") as f:
            return list(csv.DictReader(f))
    wealth, forecasts = read("wealth.csv"), read("forecasts.csv")
    days = [row["date"] for row in wealth]
    if (days != sorted(set(days)) or days[1:] != [r["date"] for r in forecasts] or
            days[:-1] != [r["information_through"] for r in forecasts]):
        raise ValueError("Account and one-day forecast calendars differ")
    check(len(forecasts),summary["sessions"],"subsequent observations")
    scores = {}
    for policy, metrics in summary["allocation"].items():
        nav = [float(r[policy]) for r in wealth]
        increments = [b/a-1 for a,b in zip(nav,nav[1:])]
        scores[policy] = math.sqrt(252)*mean(increments)/stdev(increments)
        running_peak = nav[0]
        drawdown = 0
        for balance in nav:
            running_peak = max(running_peak,balance)
            drawdown = min(drawdown,balance/running_peak-1)
        check(100*drawdown,metrics["max_drawdown_percent"],policy+" drawdown")
        check((nav[-1]/nav[0])**(252/len(increments))-1,metrics["annualized_return"],policy+" CAGR")
        check(scores[policy],metrics["sharpe"],policy+" Sharpe")
    check(scores["regime_budget"]-scores["pooled_budget"],summary["inference"]["difference"],"primary difference")
    for model, report in summary["risk"].items():
        hits = [float(r["actual"]) > float(r[model+"_var"]) for r in forecasts]
        check(sum(hits),report["metrics"]["breaches"],model+" breaches")
        for transition in report["transitions"]:
            count = sum(a==transition["previous"] and b==transition["next"] for a,b in zip(hits,hits[1:]))
            check(count,transition["count"],model+" transition count")
    for d in json.loads((directory/"decisions.json").read_text()):
        if d["formation_first"] >= d["decision"] or days[days.index(d["decision"])+1] != d["first_execution"]:
            raise ValueError("A refit breaches its execution chronology")
    print(f"Verified {len(scores)} portfolios and {len(summary['risk'])} risk forecasts on {len(forecasts)} common sessions.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,default=Path(__file__).resolve().parent/"results")
    verify(parser.parse_args().results)
