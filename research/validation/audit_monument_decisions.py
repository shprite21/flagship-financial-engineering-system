"""Independent cross-check of mature synthetic CE/PE decisions against their exported tape."""
import argparse
from datetime import timedelta
from decimal import Decimal
import json
from math import exp, log, sqrt, ceil, floor
from pathlib import Path
from statistics import NormalDist, fmean

from audit_monument_variance import Checks, digest, require, stamp


def price(spot, strike, years, rate, dividend, sigma, put):
    # Forward-price form with a separate normal CDF, and put-call parity for puts.
    forward = spot * exp((rate - dividend) * years)
    width = sigma * sqrt(years)
    d1 = log(forward / strike) / width + width / 2
    cdf = NormalDist().cdf
    call = forward * cdf(d1) - strike * cdf(d1 - width)
    return exp(-rate * years) * (call + (strike - forward if put else 0))


def audit(chart, frozen, revealed):
    checks = Checks()
    check = checks.close
    tape = chart["body"]
    issue, review = frozen["issue"], revealed["review"]
    require(chart["id"] == digest(dict(kind="monument_intraday_v1", body=tape)), "Tape identity")
    require(frozen["review"] is None and issue == revealed["issue"] == review["issue"], "Issue changed")
    require(frozen["id"] == review["issue_id"] == digest(dict(kind="monument_decision_issue_v1", body=issue))
            and revealed["id"] == digest(dict(kind="monument_decision_review_v1", body=review)), "Decision IDs")
    require(issue["signal"] == "NO SIGNAL" and issue["execution"] == tape["execution"] == "disabled"
            and issue["classification"] == "synthetic-quote-replay", "Evidence boundary")
    require(issue["fee_paise_per_side"] == 2000 and issue["stress_ticks_per_side"] == 1, "Cost assumptions")
    model = tape["model"]
    minute = issue["minute"]
    require(21 <= minute <= 44, "This audit requires a mature synthetic fixture")
    cut = stamp(model["start"]) + timedelta(minutes=minute)
    end = cut + timedelta(minutes=15)
    require(stamp(issue["cutoff"]) == cut and stamp(issue["horizon"]) == end
            and stamp(review["through"]) == end + timedelta(seconds=30.25), "Observation clocks")
    samples = tape["samples"]
    last = samples[3:4*minute:4]
    require(len(last) == len(issue["closes"]) == minute, "Incomplete observations")
    for sample, close in zip(last, issue["closes"], strict=True):
        require(sample["event"] == close["event"] and sample["spot"]["received"] == close["received"]
                and stamp(close["event"]) <= stamp(close["received"]) <= stamp(close["end"]) <= cut
                and stamp(close["end"]) == stamp(close["event"]) + timedelta(seconds=15), "Close clocks")
        check(close["spot"], sample["spot"]["value"])
    spots = [s["spot"]["value"] for s in last[-21:]]
    changes = [log(b/a) for a, b in zip(spots, spots[1:])]
    drift = 15 * fmean(changes)
    variance = 15 * (fmean(x*x for x in changes[:5]) * .94**15
                     + sum(.06 * .94**k * x*x for k, x in enumerate(reversed(changes[5:]))))
    estimates = {e["model"]: e for e in issue["prediction"]["estimates"]}
    check(estimates["ewma"]["variance"], variance, "variance")
    check(estimates["ewma"]["mean_log"], -variance/2, "variance")
    check(estimates["drift"]["mean_log"], drift, "variance")
    chain = tape["anchor"]["body"]["result"]
    eligible, net = [], {"ABSTAIN": 0}
    for j, side in enumerate(("CE", "PE")):
        leg, outcome = issue["legs"][j], review["outcomes"][j]
        term = issue["terms"]["legs"][j]
        anchor = next(l for l in chain["legs"] if l["instrument"]["contract"] == model[("call", "put")[j]])
        inst, book = anchor["instrument"], anchor["quote"]
        require(term["instrument"] == inst and not anchor["reasons"] and not leg["reasons"]
                and inst["side"] == leg["side"] == outcome["side"] == side, "Contract")
        tick = Decimal(str(inst["tick"]))
        size = inst["lot"] * inst["multiplier"]
        half = max(1, ceil((Decimal(str(book["ask"])) - Decimal(str(book["bid"]))) / (2*tick)))
        vol = anchor["mid_fit"]["iv"]
        expiry = stamp(inst["expiry"])
        require(vol == term["iv"] and half == term["anchor_half_ticks"] and expiry > end, "Anchor terms")

        def fair(spot, time, sigma):
            return price(spot, inst["strike"], (expiry-time).total_seconds()/31536000,
                         chain["rate"], chain["dividend"], sigma, j == 1) / float(tick)

        def validate(q, index):
            s = samples[index]
            received = max(stamp(s["spot"]["received"]), stamp(s[side]["received"]))
            event = stamp(s["event"])
            require(q["symbol"] == inst["symbol"] and q["instrument_version"] == digest(inst)
                    and q["sequence"] == 2*index+j and stamp(q["event"]) == event
                    and stamp(q["received"]) == received and 0 <= (received-event).total_seconds() <= 3,
                    "Receipt identity or latency")
            for field in ("ask_size", "bid_size"):
                require(q[field] == term[field] == book[field] and q[field] >= inst["lot"], "Liquidity")
            ticks = fair(s["spot"]["value"], event, vol)
            bid = max(1, floor(ticks) - half)
            check([q["bid"], q["ask"]], [float(bid*tick), float(max(bid+1, ceil(ticks)+half)*tick)])

        validate(leg["quote"], minute*4-1)
        require(stamp(leg["quote"]["received"]) <= cut, "Late issue")
        ask = Decimal(str(leg["quote"]["ask"]))
        drag = 40 + 2*tick*size
        shocks = [(-2, -.015), (-1, 0), (0, -.005), (0, .005), (1, 0), (2, .015)]
        profits = []
        for z, move in shocks:
            future = spots[-1] * exp(z*sqrt(variance) - variance/2)
            bid = tick * max(0, floor(fair(future, end, max(.01, vol+move))) - half)
            profits.append(float(round((bid-ask)*size - drag, 2)))
        mean, worst = round(fmean(profits), 2), min(profits)
        check(leg["scenario_pnl_inr"], profits)
        check([leg["mean_inr"], leg["worst_inr"]], [mean, worst])
        if mean > 0 and worst >= -.25*float(ask)*size:
            eligible.append((mean, worst, side))
        rows = review["receipts"][j]
        first = []
        for k, origin in enumerate((cut, end)):
            window = rows[2*k:2*k+2]
            for offset, q in enumerate(window, 1):
                validate(q, minute*4+60*k+offset)
                require(origin+timedelta(milliseconds=250) <= stamp(q["event"]) <= stamp(q["received"])
                        <= origin+timedelta(seconds=30.25), "Window")
            first.append(min(window, key=lambda q: (q["received"], q["sequence"])))
        require(len(rows) == 4 and outcome["status"] == "matured"
                and first == [outcome["entry"], outcome["exit"]], "Quote selection")
        entry, exit_bid = Decimal(str(first[0]["ask"])), Decimal(str(first[1]["bid"]))
        mid = (exit_bid + Decimal(str(first[1]["ask"])) - entry - Decimal(str(first[0]["bid"]))) * size / 2
        gross = (exit_bid-entry)*size
        net[side] = float(round(gross-40, 2))
        check([outcome["midpoint_pnl_inr"], outcome["net_inr"], outcome["stressed_inr"]],
              [float(round(mid, 2)), net[side], float(round(gross-drag, 2))])
    choice = max(eligible)[2] if eligible else "ABSTAIN"
    spot = "CE" if drift > 0 else "PE" if drift < 0 else "ABSTAIN"
    require(issue["illustrative_choice"] == choice and issue["spot_only"] == spot, "Comparator selection")
    check([review["selected_net_inr"], review["spot_only_net_inr"], review["no_trade_net_inr"]],
          [net[choice], net[spot], 0])
    return dict(issue=frozen["id"], review=revealed["id"], tape=chart["id"], net=net, selected=choice,
                spot_only=spot, comparisons=int(checks.count), errors=checks.worst, execution="disabled")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tape", "issue", "review"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(*(json.loads(p.read_bytes()) for p in (args.tape, args.issue, args.review)))))
