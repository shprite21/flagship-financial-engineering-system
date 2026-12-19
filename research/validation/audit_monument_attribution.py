"""Check desktop signal exports against frozen spot inputs without importing Monument."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


CASES = {
    "attribution": ([25,25,20,15,15], [80,70,30,60,50], .6, 1., .6),
    "conflict": ([3,1,0,0,0], [100,-100,30,60,50], .5, .5, .25),
    "incomplete": ([3,1,0,0,0], [100,-100,30,60,None], None, None, None),
}


def audit(frozen, samples):
    book = frozen["book"]
    require(frozen["review"] is None and frozen["id"] == digest(dict(kind="monument_forecasts_v1", body=book)),
            "Invalid forecast evidence")
    rows = book["closes"]
    require(len(rows) == 30 and not book["request"]["gap"], "Expected complete 30 minute prefix")
    marks = np.array([c["spot"] for c in rows])
    require(np.isfinite(marks).all() and np.all(marks>0), "Invalid spot history")
    history = samples["attribution"]["body"]["history"]
    require(len(history) == len(rows), "Missing feature history")
    errors = []
    for t, row in enumerate(history, 1):
        require(row["end"] == rows[t-1]["end"] and row["available"] == min(t,26) and
                row["inputs"] == digest(rows[max(t-26,0):t]), "Wrong time or window")
        require(row["prior_end"] == (rows[t-6]["end"] if t>=6 else None), "Future information")
        if t < 6:
            require(all(row[x] is None for x in ("simple","change","slope")), "Premature return")
        else:
            logs = np.log(marks[t-6:t])
            slope = np.polyfit(np.arange(6), logs, 1)[0]
            change = logs[-1]-logs[0]
            errors.extend([abs(row["simple"] - np.expm1(change)),abs(row["change"]-change),
                           abs(row["slope"]-slope)])
        if t<26:
            require(row["momentum"] is row["scale"] is None and row["reason"]=="warmup", "Premature signal")
        else:
            prior = np.diff(np.log(marks[t-26:t-5]))
            # sqrt(5 * sum(r^2) / 20), without the five target returns.
            scale = np.linalg.norm(prior)/2
            require(row["reason"] is None, "Unexpected gap")
            errors.extend([abs(row["scale"]-scale), abs(row["momentum"]-np.tanh(change/scale))])
    names = ["Momentum","Breadth","Options positioning","Futures positioning","Sector strength"]
    for name, (w,x,net,agreement,adjusted) in CASES.items():
        saved = samples[name]
        b = saved["body"]
        require(saved["id"] == digest(dict(kind="monument_attribution_v1",body=b)), "Mismatched ID")
        require(b["request"] == dict(weights=w,example=x,book=frozen["id"]) and b["history"] == history
                and b["source"] == samples["attribution"]["body"]["source"] and b["as_of"] == rows[-1]["end"]
                and b["execution"] == "disabled" and b["signal"] == "NO SIGNAL" and b["threshold"] == .2,
                "Different experiment")
        weights = np.array(w)/sum(w)
        for section, values in (("replay",[history[-1]["momentum"]]+[None]*4),
                                ("illustrative",[v/100 if v is not None else None for v in x])):
            c = b[section]
            for term, title, value, weight in zip(c["terms"], names, values, weights, strict=True):
                require(term["name"] == title and term["value"] == value and bool(term["missing"]) == (value is None),
                        "Wrong component")
                errors.append(abs(term["weight"]-weight))
                if value is None:
                    require(term["contribution"] is None, "Suppressed input counted")
                else:
                    errors.append(abs(term["contribution"]-value*weight))
            errors.append(abs(c["coverage"]-sum(weights[i] for i,v in enumerate(values) if v is not None)))
            if None in values:
                require(c["score"] is c["agreement"] is c["adjusted"] is None and c["band"] == "unavailable",
                        "Missing term bypassed")
            else:
                require(c["band"] == "positive" and (c["score"],c["agreement"],c["adjusted"]) ==
                        (net,agreement,adjusted), "Incorrect hand example")
    require(np.isfinite(errors).all() and max(errors)<1e-9, "Reference disagreement")
    return dict(ids={k:s["id"] for k,s in samples.items()},book=frozen["id"],checks=len(errors),
                max_error=float(max(errors)),last=history[-1],source=samples["attribution"]["body"]["source"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles",type=Path,nargs="+")
    args = parser.parse_args()
    copies = [{name:(p/f"{width}-{name}.json").read_bytes() for name in ("forecast",*CASES)}
              for p in args.profiles for width in (1440,1920,1366)]
    require(all(files==copies[0] for files in copies),"Desktop exports differ")
    report = audit(json.loads(copies[0]["forecast"]),{name:json.loads(copies[0][name]) for name in CASES})
    print(json.dumps(dict(**report,copies=len(copies)),sort_keys=True))
