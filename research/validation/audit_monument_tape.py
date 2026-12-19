"""Check the browser's simulated hour independently of the engine and its closed-form pricer."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from math import exp, fsum, isfinite, log, pi, sqrt
from pathlib import Path

from scipy.integrate import quad
from scipy.special import ndtri

instant = datetime.fromisoformat
MINUTE = timedelta(minutes=1)
YEAR = 365 * 86400


def require(condition, name):
    if not condition:
        raise ValueError(name)


def hash_json(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def premium(spot, strike, years, rate, dividend, vol, side):
    # Integrate the discounted payoff over the normal shock, splitting at the strike.
    scale = vol * sqrt(years)
    forward_log = log(spot) + (rate - dividend - vol**2 / 2) * years
    split = (log(strike) - forward_log) / scale
    require(-12 < split < 12, "Strike outside reference integral")
    sign, lower, upper = (1, split, 12) if side == "CE" else (-1, -12, split)

    def value(z):
        return sign * (exp(forward_log + scale * z) - strike) * exp(-z**2 / 2)

    result, error = quad(value, lower, upper, epsabs=1e-10, epsrel=1e-12)
    require(error < 1e-8, "Payoff integral did not converge")
    return exp(-rate * years) * result / sqrt(2 * pi)


def audit(raw, original):
    saved, snapshot = json.loads(raw), json.loads(original)
    body = saved["body"]
    require(body["classification"] == "synthetic-model" and body["execution"] == "disabled"
            and body["schema_version"] == 1, "Expected disabled synthetic path")
    require(saved["id"] == hash_json(dict(kind="monument_intraday_v1", body=body)), "Digest mismatch")
    req = body["request"]
    require(snapshot == body["anchor"] and req["anchor"] == snapshot["id"], "Snapshot mismatch")
    chain, terms = snapshot["body"]["result"], body["model"]
    chosen, = [leg["instrument"] for leg in chain["legs"] if leg["instrument"]["contract"] == req["contract"]]
    pair = [leg for leg in chain["legs"] if leg["instrument"]["strike"] == chosen["strike"]]
    require(chain["analysis_ready"] and len(pair) == 2 and req["latency"] == "delayed", "Wrong browser case")
    vol = fsum(item["mid_fit"]["iv"] for item in pair) / 2
    cutoff = instant(chain["cutoff"])
    start = cutoff.replace(second=0, microsecond=0) + (5 - cutoff.minute % 5) * MINUTE
    spot = chain["spot"]["value"]
    seed = hash_json(["monument-path-v1", cutoff.isoformat(), spot])
    require(seed == terms["seed"] and start == instant(terms["start"]) and vol == terms["option_vol"]
            and terms["selected"] == chosen["side"], "Scenario parameters differ")
    lifetime = (instant(chain["future_expiry"]) - start).total_seconds()
    step = chain["vix"]["value"] / 100 * sqrt(15 / YEAR)
    samples = body["samples"]
    require(len(samples) == 240, "Incomplete samples")
    errors = []
    for i, tick in enumerate(samples):
        event = start + timedelta(seconds=i * 15)
        require(event == instant(tick["event"]), "Wrong sample clock")
        if i:
            quantile = (int(hash_json([seed, i])[:13], 16) + 0.5) / 2**52
            spot *= exp(step * ndtri(quantile) - step**2 / 2)
        future = spot + (chain["future"]["value"] - chain["spot"]["value"]) * (1 - 15 * i / lifetime)
        years = (instant(chain["expiry"]) - event).total_seconds() / YEAR
        for key, latency in (("spot", 40), ("future", 80), ("CE", 120), ("PE", 120)):
            if key == chosen["side"] and i == 67:
                latency = 20000
            require(instant(tick[key]["received"]) == event + timedelta(milliseconds=latency), "Wrong receipt")
            expected = spot if key == "spot" else future if key == "future" else premium(
                spot, chosen["strike"], years, chain["rate"], chain["dividend"], vol, key)
            error = abs(expected - tick[key]["value"])
            require(isfinite(error) and error <= 1e-8, "Price mismatch")
            errors.append(error)

    gaps = []
    for width, group in ((1, "minutes"), (5, "five")):
        rows = body["series"][group]
        require(len(rows) == 60 // width, "Wrong bar count")
        for key in ("spot", "future", "CE", "PE"):
            closes, amounts = [], []
            for j, row in enumerate(rows):
                begin, end = start + j * width * MINUTE, start + (j + 1) * width * MINUTE
                require((instant(row["start"]), instant(row["end"])) == (begin, end), "Wrong interval")
                chunk = [s for s in samples if begin <= instant(s["event"]) < end]
                candle = row[key]
                if key == chosen["side"] and begin <= start + 16 * MINUTE < end:
                    require(candle is None, "Late mark repaired")
                    closes, amounts = [], None
                    gaps.append([group, key, j + 1])
                    continue
                prices = [s[key]["value"] for s in chunk]
                require(candle is not None and candle["last_event"] == chunk[-1]["event"]
                        and candle["received"] == chunk[-1][key]["received"], "Missing price or wrong clock")
                require([candle[k] for k in ("first", "high", "low", "last")] ==
                        [prices[0], max(prices), min(prices), prices[-1]], "OHLC mismatch")
                closes.append(prices[-1])
                if amounts is not None:
                    amounts.extend(prices)
                twap = fsum(amounts) / len(amounts) if amounts else None
                ema = None
                if len(closes) >= 20:
                    # Explicit historical weights instead of the incremental update.
                    decay = 19 / 21
                    ema = fsum(closes[:20]) / 20 * decay**(len(closes) - 20)
                    ema += fsum(price * (2 / 21) * decay**i for i, price in enumerate(reversed(closes[20:])))
                for label, target in (("twap", twap), ("ema20", ema)):
                    value = candle[label]
                    require(value is None if target is None else value is not None and abs(value - target) < 1e-8,
                            "Wrong indicator or availability")
    return dict(id=saved["id"], anchor=snapshot["id"], price_checks=len(errors), max_error=max(errors),
                gaps=gaps, sha256=sha256(raw).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", nargs="+", type=Path)
    args = parser.parse_args()
    pairs = []
    for p in args.profiles:
        runs = json.loads((p / "checks.json").read_bytes())["results"]
        widths = [run["width"] for run in runs if "verifiedTape" in run]
        require(widths in ([1440, 1920, 1366], [1440, 1024, 390]), "Unexpected display coverage")
        pairs.extend(((p / f"{width}-tape.json").read_bytes(), (p / f"{width}-anchor.json").read_bytes())
                     for width in widths)
    require(all(pair == pairs[0] for pair in pairs), "Browser exports differ")
    result = audit(*pairs[0])
    print(json.dumps(dict(**result, downloads=len(pairs)), sort_keys=True))


if __name__ == "__main__":
    main()
