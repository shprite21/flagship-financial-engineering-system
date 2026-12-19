"""Matched European books. Fit total variance on scaled log-forward strikes, without extrapolation."""
from datetime import timedelta
from math import exp, fsum, isfinite, log, sqrt
from typing import Literal

from data.index_chain import Cycle, Digest, Identifier, Instant, Record
from monument.chain import Chain
from qresearch.index_options import european

YEAR = 365 * 86400
EPS = 1e-9
GRID = tuple(i / 1000 for i in range(-25, 26))


class Node(Record):
    contract: Identifier
    side: Literal["CE", "PE"]
    strike: float
    k: float
    bid: float
    mid: float
    ask: float
    size_lots: float
    bid_iv: float
    mid_iv: float
    ask_iv: float
    holdout: bool
    weight: float
    fitted_iv: float
    fitted_price: float
    residual: float
    atm_sensitivity: float
    parity_low: float
    parity_high: float
    parity_target: float
    violations: tuple[str, ...]


class Fit(Record):
    snapshot: Digest
    cycle: Cycle
    expiry: Instant
    years: float
    forward: float
    discount: float
    domain: tuple[float, float]
    coefficients: tuple[float, float, float]
    condition: float
    objective: float
    test_rmse: float
    bid_stress: float
    ask_stress: float
    nodes: tuple[Node, ...]


class Slice(Record):
    expiry: Instant
    years: float
    forward: float
    share: float
    domain: tuple[float, float]
    iv: tuple[float | None, ...]
    atm: float
    move_points: float
    call25: float | None
    put25: float | None
    reversal: float | None
    butterfly: float | None
    violations: tuple[str, ...]


class Report(Record):
    cutoff: Instant
    spot: float
    rate: float
    dividend: float
    fits: tuple[Fit, Fit]
    grid: tuple[float, ...]
    slices: tuple[Slice, ...]
    min_calendar_change: float
    min_calendar_k: float
    flags: tuple[str, ...]


def dot(a, b):
    return fsum(x * y for x, y in zip(a, b, strict=True))


def basis(k):
    return (1., 100 * k, (100 * k)**2)


def inverse(gram):
    """Three columns only. Pivot explicitly and screen the scaled normal system."""
    rows = [list(row) + [float(i == j) for j in range(3)] for i, row in enumerate(gram)]
    for i in range(3):
        p = max(range(i, 3), key=lambda j: abs(rows[j][i]))
        rows[i], rows[p] = rows[p], rows[i]
        pivot = rows[i][i]
        if abs(pivot) < 1e-14:
            raise ValueError("Unidentified smile")
        rows[i] = [x / pivot for x in rows[i]]
        for j in range(3):
            if j != i:
                rows[j] = [x - rows[j][i] * y for x, y in zip(rows[j], rows[i])]
    inv = [r[3:] for r in rows]
    def norm(m):
        return max(fsum(map(abs, r)) for r in m)

    condition = norm(inv) * norm(gram)
    if not isfinite(condition) or condition > 1e8:
        raise ValueError("Ill-conditioned smile")
    return inv, condition


def minimum(coeff, domain):
    """Exact extrema candidates for a quadratic on the shared closed interval."""
    lo, hi = domain
    candidates = [lo, hi]
    if coeff[2] > 0:
        vertex = -coeff[1] / (200 * coeff[2])
        if lo < vertex < hi:
            candidates.append(vertex)
    return min((dot(coeff, basis(k)), k) for k in candidates)


def quote_checks(strikes, prices, forward, discount, side):
    """Mid or theoretical prices only. Report the right endpoint of a bad finite difference."""
    violations = [[] for _ in strikes]
    sign = 1 if side == "CE" else -1
    slope = None
    for i, (strike, price) in enumerate(zip(strikes, prices, strict=True)):
        floor = discount * max(sign * (forward - strike), 0)
        cap = discount * (forward if side == "CE" else strike)
        if price < floor - EPS or price > cap + EPS:
            violations[i].append("bound")
        if i:
            distance = strike - strikes[i-1]
            if distance <= 0:
                raise ValueError("Duplicate or unordered strike")
            current = (price - prices[i-1]) / distance
            if not -discount - EPS <= sign * current <= EPS:
                violations[i].append("vertical")
            if slope is not None and current < slope - EPS:
                violations[i].append("convexity")
            slope = current
    return violations


def fit(chain: Chain, key: str):
    t = chain.years
    if not chain.analysis_ready or t <= 0 or chain.expected != len(chain.legs) or chain.usable != chain.expected:
        raise ValueError("Complete snapshot required")
    f = chain.spot.value * exp((chain.rate - chain.dividend) * t)
    d = exp(-chain.rate * t)
    legs = chain.legs
    strikes = [leg.instrument.strike for leg in legs[::2]]
    if len(strikes) < 7 or len(legs) != 2 * len(strikes):
        raise ValueError("Insufficient paired strikes")
    # Both sides of every fourth interior strike stay out of every calibration.
    raw = []
    for i, leg in enumerate(legs):
        instrument, quote = leg.instrument, leg.quote
        if (instrument.side != ("PE" if i % 2 else "CE") or instrument.strike != strikes[i//2]
                or instrument.expiry != chain.expiry or leg.reasons or not quote or leg.mid is None
                or not quote.event <= quote.received <= chain.cutoff
                or min(quote.bid_size or 0, quote.ask_size or 0) < instrument.lot
                or any(not g or g.status != "ok" or not g.iv for g in (leg.bid_fit, leg.mid_fit, leg.ask_fit))):
            raise ValueError("Unavailable or incompatible quote")
        bid, mid, ask = leg.bid_fit.iv, leg.mid_fit.iv, leg.ask_fit.iv
        if (not 0 < bid < mid < ask or quote.bid is None or quote.ask is None
                or not quote.bid < leg.mid < quote.ask):
            raise ValueError("Invalid quote band")
        lots = min(quote.bid_size, quote.ask_size) / instrument.lot
        k = log(instrument.strike / f)
        holdout = i//2 % 4 == 2 and i//2 < len(strikes) - 1
        width = (ask**2 - bid**2) * t
        if width < 1e-14:
            raise ValueError("Unresolved quote width")
        weight = 0. if holdout else lots / width**2
        raw.append(dict(contract=instrument.contract, side=instrument.side, strike=instrument.strike, k=k,
                        bid=quote.bid, mid=leg.mid, ask=quote.ask, size_lots=lots, bid_iv=bid,
                        mid_iv=mid, ask_iv=ask, holdout=holdout, weight=weight))
    domain = raw[0]["k"], raw[-1]["k"]
    if not domain[0] < 0 < domain[1]:
        raise ValueError("Forward outside strike coverage")
    total = fsum(q["weight"] for q in raw)
    x = [basis(q["k"]) for q in raw]
    for q in raw:
        q["weight"] /= total
    gram = [[fsum(q["weight"] * v[i] * v[j] for v, q in zip(x, raw))
             for j in range(3)] for i in range(3)]
    inv, condition = inverse(gram)
    # Linear map from each observed total variance to each coefficient.
    influence = [[dot(row, v) * q["weight"] for v, q in zip(x, raw)] for row in inv]

    def solve(field):
        variances = [q[field]**2 * t for q in raw]
        return tuple(dot(r, variances) for r in influence)

    coeff = solve("mid_iv")
    if minimum(coeff, domain)[0] <= 0:
        raise ValueError("Nonpositive fitted variance")
    atm = sqrt(coeff[0] / t)
    checks = {side: quote_checks(strikes, [q["mid"] for q in raw[offset::2]], f, d, side)
              for offset, side in enumerate(("CE", "PE"))}
    nodes = []
    for i, q in enumerate(raw):
        call, put = raw[2*(i//2):2*(i//2)+2]
        low, high = call["bid"] - put["ask"], call["ask"] - put["bid"]
        target = d * (f - q["strike"])
        issues = checks[q["side"]][i//2]
        if not low - EPS <= target <= high + EPS:
            issues.append("parity")
        iv = sqrt(dot(coeff, x[i]) / t)
        price = european(f, q["strike"], t, chain.rate, iv, q["side"], forward=True).price
        nodes.append(Node(**q, fitted_iv=iv, fitted_price=price, residual=price - q["mid"],
                          atm_sensitivity=influence[0][i] * q["mid_iv"] / atm,
                          parity_low=low, parity_high=high, parity_target=target, violations=tuple(issues)))
    test = [n.residual**2 for n in nodes if n.holdout]
    objective = fsum(n.weight * ((n.fitted_iv**2 - n.mid_iv**2) * t)**2 for n in nodes)
    return Fit(snapshot=key, cycle=chain.cycle, expiry=chain.expiry, years=t, forward=f, discount=d,
               domain=domain, coefficients=coeff, nodes=tuple(nodes), condition=condition, objective=objective,
               test_rmse=sqrt(fsum(test) / len(test)), bid_stress=sqrt(solve("bid_iv")[0] / t),
               ask_stress=sqrt(solve("ask_iv")[0] / t))


def interpolate(chain: Chain, fits: tuple[Fit, Fit], share: float):
    """Fixed log-forward moneyness. Restrict interpolated tenors to common support."""
    if not 0 <= share <= 1:
        raise ValueError("No maturity extrapolation")
    near, far = fits
    expiry = near.expiry + share * (far.expiry - near.expiry)
    years = (expiry - chain.cutoff).total_seconds() / YEAR
    spot = chain.spot.value
    forward = spot * exp((chain.rate - chain.dividend) * years)
    discount = exp(-chain.rate * years)
    domain = (max(f.domain[0] for f in fits), min(f.domain[1] for f in fits))
    if share in (0, 1):
        domain = fits[int(share)].domain
    coeff = tuple((1-share) * a + share * b for a, b in zip(near.coefficients, far.coefficients))

    def iv(k):
        return sqrt(dot(coeff, basis(k)) / years)

    def price(k, side):
        return european(spot, forward * exp(k), years, chain.rate, iv(k), side, dividend=chain.dividend)

    # Include both coverage boundaries, the chart mesh and actual observed strikes.
    support = set(domain) | set(GRID) | {log(n.strike/forward) for f in fits for n in f.nodes}
    mesh = sorted(k for k in support if domain[0] <= k <= domain[1])
    unique = {forward * exp(k): k for k in mesh}
    strikes = list(unique)
    model = {side: [price(k, side) for k in unique.values()] for side in ("CE", "PE")}
    problems = set()
    for side, values in model.items():
        issues = quote_checks(strikes, [p.price for p in values], forward, discount, side)
        problems.update(label for labels in issues for label in labels)
    for strike, call, put in zip(strikes, model["CE"], model["PE"]):
        if abs(call.price - put.price - discount * (forward - strike)) > EPS:
            problems.add("parity")

    def delta_vol(side):
        # Unadjusted BSM spot delta. Do not invent a wing if support is too narrow.
        target = .25 if side == "CE" else -.25
        deltas = [p.delta for p in model[side]]
        if any(a < b - EPS for a, b in zip(deltas, deltas[1:])):
            problems.add("nonmonotone_delta")
            return None
        if not deltas[-1] <= target <= deltas[0]:
            return None
        lo, hi = domain
        for _ in range(50):
            mid = (lo + hi) / 2
            if price(mid, side).delta > target:
                lo = mid
            else:
                hi = mid
        return iv((lo + hi) / 2)

    call25, put25 = delta_vol("CE"), delta_vol("PE")
    atm = iv(0.)
    paired = call25 is not None and put25 is not None
    return Slice(expiry=expiry, years=years, forward=forward, share=share, domain=domain, atm=atm,
                 move_points=spot * atm * sqrt(years), call25=call25, put25=put25,
                 reversal=call25 - put25 if paired else None,
                 butterfly=(call25 + put25) / 2 - atm if paired else None,
                 iv=tuple(iv(k) if domain[0] <= k <= domain[1] else None for k in GRID),
                 violations=tuple(sorted(problems)))


def analyze(near: Chain, far: Chain, weekly_id: str, monthly_id: str):
    fields = ("cutoff", "spot", "rate", "dividend", "underlying", "provider", "rights",
              "source_sha256", "scenario", "future", "future_expiry", "vix")
    if (near.cycle != "weekly" or far.cycle != "monthly" or not near.cutoff < near.expiry < far.expiry
            or any(getattr(near, attr) != getattr(far, attr) for attr in fields)
            or any(c.years != (c.expiry-c.cutoff).total_seconds() / YEAR for c in (near, far))):
        raise ValueError("Incompatible snapshots")
    fits = fit(near, weekly_id), fit(far, monthly_id)
    slices = tuple(interpolate(near, fits, i/8) for i in range(9))
    diff = tuple(b-a for a, b in zip(fits[0].coefficients, fits[1].coefficients))
    change, k = minimum(diff, slices[1].domain)
    flags = {"quote_" + v for f in fits for n in f.nodes for v in n.violations}
    flags.update("fit_" + v for sl in slices for v in sl.violations)
    if change < -1e-12:
        flags.add("calendar")
    return Report(cutoff=near.cutoff, spot=near.spot.value, rate=near.rate, dividend=near.dividend,
                  fits=fits, grid=GRID, slices=slices, min_calendar_change=change,
                  min_calendar_k=k, flags=tuple(sorted(flags)))
