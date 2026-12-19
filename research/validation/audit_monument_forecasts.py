"""Reconstruct the forecast and realized history from desktop exports, without importing the engine."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from math import exp, log, sqrt
from pathlib import Path

import numpy as np
from scipy.special import ndtri
from scipy.stats import foldnorm, lognorm

MODELS = ("rolling", "ewma", "drift")
STEPS = (5, 15, 30, 60)
LABELS = ("down", "flat", "up")
M = timedelta(minutes=1)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def audit(frozen, evaluated, path):
    book, review = frozen["book"], evaluated["review"]
    require(frozen["review"] is None and evaluated["book"] == book and book["execution"] == "disabled"
            and book["signal"] == "NO SIGNAL" and book["classification"] == "synthetic-replay", "Invalid book")
    require(frozen["id"] == review["book"] == digest(dict(kind="monument_forecasts_v1", body=book))
            and evaluated["id"] == digest(dict(kind="monument_forecast_review_v1", body=review)), "Wrong ID")
    require(book["request"] == dict(tape=path["id"], minute=30, gap=False) and
            path["id"] == digest(dict(kind="monument_intraday_v1", body=path["body"])), "Unrelated tape")
    require(book["band"] == .0005 and book["window"] == 20 and book["decay"] == .94, "Unregistered model")
    inputs, outcomes = book["closes"], review["subsequent"]
    require(len(inputs) == 30 and len(outcomes) == review["advance"] == 60, "Incorrect observation split")
    require(book["as_of"] == inputs[-1]["end"] and review["through"] == outcomes[-1]["end"], "Clock mismatch")
    model = path["body"]["model"]
    start = datetime.fromisoformat(model["start"])
    # Calculate all simulated closes from independent Gaussian quantiles, including the continuation.
    variance = model["spot_vol"]**2 * 15 / 31536000
    u = [(int(digest([model["seed"], i])[:13], 16)+.5)/2**52 for i in range(1, 360)]
    prices = model["spot"] * np.exp(np.cumsum(ndtri(u)*sqrt(variance)-variance/2))[2::4]
    for i, row in enumerate(inputs+outcomes):
        close = start + (i+1)*M
        require(datetime.fromisoformat(row["end"]) == close and datetime.fromisoformat(row["event"]) ==
                close-timedelta(seconds=15) and datetime.fromisoformat(row["received"]) ==
                close-timedelta(milliseconds=14960), "Mark clock changed")
        require(abs(row["spot"] - prices[i]) < 1e-8, "Spot path mismatch")
        if i<60:
            require(row["spot"] == path["body"]["samples"][4*i+3]["spot"]["value"], "Chart mismatch")
    matches = {row["forecast"]: row for row in review["matches"]}
    require(len(matches) == len(review["matches"]) == 40 and len(book["predictions"]) == 120, "Coverage")
    origin_ids, errors, totals = set(), [], {}
    weights = np.array([.94**15/5]*5+[.06*.94**i for i in range(14,-1,-1)])
    returns = np.diff(np.log(prices))
    for j, row in enumerate(book["predictions"]):
        t, h = 1+j//4, STEPS[j%4]
        subset = inputs[max(0,t-21):t]
        issued, due = start+t*M, start+(t+h)*M
        require(row["inputs"] == digest(subset) and row["id"] == digest([
            "nifty-spot-minute-v1", book["source"], row["inputs"], h]), "Information identity")
        require(row["origin"] == t and row["horizon"] == h and datetime.fromisoformat(row["issued"]) == issued
                and datetime.fromisoformat(row["due"]) == due and row["available"] == len(subset), "Target mismatch")
        origin_ids.add(row["id"])
        if t <= 20:
            require(row["reason"] == "warmup" and not row["estimates"] and row["id"] not in matches, "Warm-up leak")
            continue
        label = matches[row["id"]]
        require(row["reason"] is None and label["due"] == row["due"] and label["origin"] == t and
                label["horizon"] == h and datetime.fromisoformat(review["through"]) >= due, "Premature label")
        train = returns[t-21:t-1]
        test = returns[t-1:t+h-1]
        rv, actual = test @ test, test.sum()
        realized = np.expm1(actual)
        direction = 0 if realized < -.0005 else 2 if realized > .0005 else 1
        require(label["direction"] == LABELS[direction] and abs(label["price"]-prices[t+h-1]) < 1e-8,
                "Wrong target price or class")
        errors.extend([abs(rv-label["realized_variance"]), abs(actual-label["actual_log"])])
        for name, est, loss in zip(MODELS, row["estimates"], label["losses"], strict=True):
            require(est["model"] == loss["model"] == name, "Model substitution")
            v = h*(np.mean(train**2) if name == "rolling" else weights @ (train**2))
            mu = h*train.mean() if name == "drift" else -v/2
            sigma, spot = sqrt(v), prices[t-1]
            scale = spot * exp(mu)
            lo, hi = lognorm.cdf([spot*.9995, spot*1.0005], s=sigma, scale=scale)
            prob = np.array([lo, hi-lo, 1-hi])
            levels = lognorm.ppf([.05,.5,.95], s=sigma, scale=scale)
            expected = lognorm.mean(s=sigma, scale=scale)
            magnitude = foldnorm.mean(abs(mu)/sigma, scale=sigma)
            target = np.eye(3)[direction]
            brier = np.sum((target-prob)**2)
            qlike = log(v)+rv/v
            error = actual-mu
            inside = float(levels[0]<=prices[t+h-1]<=levels[-1])
            require(bool(inside) == loss["covered"], "Wrong coverage")
            for field, value in dict(mean_log=mu, variance=v, sigma=sigma, mean_return=expected/spot-1,
                                     mean_abs_log=magnitude, mean_price=expected/spot).items():
                observed = est[field]/spot if field=="mean_price" else est[field]
                errors.append(abs(value-observed))
            errors.extend(abs(prob-est["probabilities"]))
            errors.extend(abs(levels-est["quantiles"])/spot)
            errors.extend([abs(loss["brier"]-brier), abs(loss["qlike"]-qlike), abs(loss["error_log"]-error)])
            totals.setdefault((h,name), []).append([brier,qlike,error,inside,*prob,*target])
    require(len(origin_ids)==120 and len(review["summary"])==12, "Wrong forecast dimensions")
    for item, (key, values) in zip(review["summary"], totals.items(), strict=True):
        require((item["horizon"],item["model"]) == key and item["eligible"]==item["scored"]==10
                and item["pending"]==item["unmatched"]==0, "Inconsistent aggregation")
        matrix = np.array(values)
        avg = matrix.mean(axis=0)
        errors.extend(abs(avg[4:7]-item["forecast_share"]))
        errors.extend(abs(avg[7:]-item["actual_share"]))
        for field, expected in dict(brier=avg[0], qlike=avg[1], mae_log=np.mean(abs(matrix[:,2])),
                                    coverage=avg[3], bias_last_five=matrix[-5:,2].mean()).items():
            errors.append(abs(item[field]-expected))
    require(np.isfinite(errors).all() and max(errors)<1e-8, "Independent score or probability mismatch")
    delta = np.mean(np.array(totals[5,"ewma"])[:,1]-np.array(totals[5,"rolling"])[:,1])
    return dict(book=frozen["id"],review=evaluated["id"],matched=40,warmup=80,loss_vectors=120,
                checks=len(errors),max_error=float(max(errors)),ewma_minus_rolling_5m_qlike=float(delta))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", type=Path, nargs="+")
    args = parser.parse_args()
    packages = [tuple((p/f"{w}-{suffix}.json").read_bytes() for suffix in ("forecast","review","tape"))
                for p in args.profiles for w in (1440,1920,1366)]
    require(all(bundle==packages[0] for bundle in packages), "Desktop downloads differ")
    summary = audit(*map(json.loads,packages[0]))
    print(json.dumps(dict(**summary, copies=len(packages), digests=[sha256(x).hexdigest() for x in packages[0]]),
                     sort_keys=True))
