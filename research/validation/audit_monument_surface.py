"""Independently check the paired desktop downloads. Uses no engine modules."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from math import exp, log, sqrt
from pathlib import Path

import numpy as np
from scipy.optimize import brentq
from scipy.special import ndtr


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(kind, body):
    raw = json.dumps(dict(kind=kind, body=body), ensure_ascii=False, allow_nan=False,
                     separators=(",", ":"), sort_keys=True).encode()
    return sha256(raw).hexdigest()


def premium(spot, t, rate, dividend, strike, sign, vol):
    prepaid, pv = spot * exp(-dividend*t), strike * exp(-rate*t)
    width = vol * sqrt(t)
    d1 = log(prepaid/pv)/width + width/2
    return sign * (prepaid*ndtr(sign*d1) - pv*ndtr(sign*(d1-width)))


def audit(study, anchor):
    body = study["body"]
    require(study["id"] == fingerprint("monument_surface_v1", body), "Study digest mismatch")
    require(anchor == body["weekly"] and anchor["id"] == body["anchor"], "Wrong captured snapshot")
    require(body["execution"] == "disabled" and body["classification"] == "synthetic-fit", "Unexpected mode")
    r = body["report"]
    require(r["flags"] == [] and len(r["fits"]) == 2 and len(r["slices"]) == 9, "Unexpected fixture")
    cutoff = datetime.fromisoformat(r["cutoff"])
    spot, rate, dividend = r["spot"], r["rate"], r["dividend"]
    errors, coefficients, stats, domains = [], [], {}, []
    for cycle, fit in zip(("weekly", "monthly"), r["fits"], strict=True):
        saved = body[cycle]
        require(fit["snapshot"] == saved["id"] == fingerprint("monument_chain_v1", saved["body"]),
                "Wrong expiry digest")
        book = saved["body"]["inputs"]
        require(book["cycle"] == cycle and book["cutoff"] == r["cutoff"] and book["spot"]["value"] == spot
                and book["rate"] == rate and book["dividend"] == dividend, "Incompatible clocks or carry")
        t = (datetime.fromisoformat(book["expiry"]) - cutoff).total_seconds()/31536000
        forward = spot * exp((rate-dividend)*t)
        require(abs(fit["forward"]-forward) < 1e-10 and fit["years"] == t, "Incorrect forward")
        quotes = {q["symbol"]: q for q in book["quotes"]}
        nodes = {n["contract"]: n for n in fit["nodes"]}
        require(len(nodes) == len(quotes) == len(book["contracts"]) == 42, "Incomplete book")
        rows = []
        reserved = {24600, 24800, 25000, 25200, 25400}
        for instrument in book["contracts"]:
            node, quote = nodes[instrument["contract"]], quotes[instrument["symbol"]]
            strike = instrument["strike"]
            bid, ask = quote["bid"], quote["ask"]
            mid = (bid+ask)/2
            require(datetime.fromisoformat(quote["event"]) <= datetime.fromisoformat(quote["received"]) <= cutoff,
                    "Future mark")
            require((node["bid"], node["mid"], node["ask"], node["side"], node["strike"], node["holdout"]) ==
                    (bid, mid, ask, instrument["side"], strike, strike in reserved), "Changed quote or split")
            sign = 1 if node["side"] == "CE" else -1
            args = (spot, t, rate, dividend, strike, sign)
            vols = [brentq(lambda v: premium(*args, v)-p, 1e-7, 5, xtol=1e-14) for p in (bid, mid, ask)]
            errors.extend(abs(iv-node[label]) for iv, label in zip(vols, ("bid_iv", "mid_iv", "ask_iv")))
            k = log(strike/forward)
            lots = min(quote["bid_size"], quote["ask_size"]) / instrument["lot"]
            weight = 0 if strike in reserved else lots/(t*(vols[2]**2-vols[0]**2))**2
            rows.append((node, k, weight, t*vols[1]**2, args))
        x = np.array([k for _, k, *_ in rows])
        domains.append((x.min(), x.max()))
        w = np.array([v[2] for v in rows])
        w /= w.sum()
        y = np.array([v[3] for v in rows])
        coeff = np.polynomial.polynomial.polyfit(x, y, deg=2, w=np.sqrt(w))
        coefficients.append(coeff)
        residuals, outside, price_errors = [], 0, []
        for (n, k, _, _, args), weight in zip(rows, w):
            require(abs(weight-n["weight"]) < 1e-8, "Wrong weight")
            vol = sqrt(np.polynomial.polynomial.polyval(k, coeff)/t)
            errors.append(abs(vol-n["fitted_iv"]))
            price = premium(*args, vol)
            price_errors.append(abs(price-n["fitted_price"]))
            outside += int(price < n["bid"] or price > n["ask"])
            if n["holdout"]:
                residuals.append((price-n["mid"])**2)
        rmse = sqrt(np.mean(residuals))
        require(len(residuals) == 10 and abs(rmse-fit["test_rmse"]) < 1e-7 and max(price_errors)<1e-7,
                "Failed held-out repricing")
        stats[cycle] = dict(rmse=rmse, outside=outside, max_price_error=max(price_errors))

    common = max(d[0] for d in domains), min(d[1] for d in domains)
    grid_count = missing = 0
    for i, sl in enumerate(r["slices"]):
        t = (datetime.fromisoformat(sl["expiry"])-cutoff).total_seconds()/31536000
        lo, hi = domains[0] if i == 0 else domains[1] if i == 8 else common
        coefs = (coefficients[0]*(8-i)+coefficients[1]*i)/8
        require(sl["share"] == i/8 and sl["years"] == t and len(sl["iv"]) == len(r["grid"]) == 51,
                "Wrong interpolation")
        for k, iv in zip(r["grid"], sl["iv"]):
            if lo <= k <= hi:
                errors.append(abs(sqrt(np.polynomial.polynomial.polyval(k, coefs)/t)-iv))
                grid_count += 1
            else:
                require(iv is None, "Extrapolated a missing cell")
                missing += 1
    require(max(errors) < 1e-9, "Independent IV tolerance exceeded")
    return dict(id=study["id"], anchor=anchor["id"], cycles=stats, grid=grid_count,
                masked=missing, max_iv_error=max(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", nargs="+", type=Path)
    args = parser.parse_args()
    pairs = [((p/f"{w}-surface.json").read_bytes(), (p/f"{w}-anchor.json").read_bytes())
             for p in args.profiles for w in (1366, 1440, 1920)]
    require(all(item == pairs[0] for item in pairs), "Desktop downloads differ")
    raw, captured = pairs[0]
    print(json.dumps(dict(**audit(json.loads(raw), json.loads(captured)), downloads=len(pairs),
                          sha256=sha256(raw).hexdigest()), sort_keys=True))
