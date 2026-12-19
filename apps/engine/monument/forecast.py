"""Causal distribution baselines for synthetic NIFTY minute closes. No strategy or order signal."""
from datetime import timedelta
from decimal import Decimal
from math import exp, expm1, fsum, log, log1p, sqrt
from statistics import NormalDist
from typing import Literal

from data.index_chain import Digest, Instant, Price, Record
from evidence.storage import digest

MINUTE = timedelta(minutes=1)
HORIZONS = (5, 15, 30, 60)
MODELS = ("rolling", "ewma", "drift")
MODE = Literal["rolling", "ewma", "drift"]
WINDOW = 20
DECAY = .94
BAND = .0005
FLOOR = 1e-16
N = NormalDist()
LIMIT = N.inv_cdf(.95)


class Close(Record):
    end: Instant
    event: Instant | None
    received: Instant | None
    spot: Price | None


class Estimate(Record):
    model: MODE
    mean_log: float
    mean_return: float
    mean_abs_log: float
    mean_price: Price
    variance: float
    sigma: float
    quantiles: tuple[float, float, float]
    probabilities: tuple[float, float, float]  # down, inside the band, up


class Prediction(Record):
    id: Digest
    inputs: Digest
    origin: int
    issued: Instant
    horizon: int
    due: Instant
    available: int
    reason: Literal["warmup", "missing_close", "zero_variance", "outside_domain"] | None
    estimates: tuple[Estimate, ...]


class Loss(Record):
    model: MODE
    brier: float
    qlike: float
    error_log: float
    covered: bool


class Match(Record):
    forecast: Digest
    origin: int
    horizon: int
    due: Instant
    price: Price
    actual_log: float
    realized_variance: float
    direction: Literal["down", "flat", "up"]
    losses: tuple[Loss, Loss, Loss]


class Metrics(Record):
    model: MODE
    horizon: int
    eligible: int
    pending: int
    unmatched: int
    scored: int
    brier: float | None
    qlike: float | None
    mae_log: float | None
    coverage: float | None
    bias_last_five: float | None
    forecast_share: tuple[float, float, float] | None
    actual_share: tuple[float, float, float] | None


def check_clock(closes: tuple[Close, ...]):
    if not closes or len(closes) > 120:
        raise ValueError("Invalid close count")
    for i, row in enumerate(closes):
        if row.end != closes[0].end + i*MINUTE or row.end.microsecond or row.end.second:
            raise ValueError("Misaligned clock")
        if row.spot is None:
            if row.event is not None or row.received is not None:
                raise ValueError("Inconsistent missing observation")
        elif (row.event != row.end - timedelta(seconds=15) or row.received is None
              or not row.event <= row.received <= row.end):
            raise ValueError("Unavailable mark at deadline")


def distribution(model, spot, mu, variance):
    if not FLOOR < variance <= .5 or abs(mu) > .5:
        raise ValueError("Unsupported distribution")
    sigma = sqrt(variance)
    down = N.cdf((log1p(-BAND)-mu)/sigma)
    up = N.cdf((mu-log1p(BAND))/sigma)
    flat = max(0., 1-down-up)
    magnitude = 2*sigma*N.pdf(mu/sigma) + mu*(2*N.cdf(mu/sigma)-1)
    return Estimate(model=model, mean_log=mu, mean_return=expm1(mu + variance/2),
                    mean_abs_log=magnitude, mean_price=spot*exp(mu + variance/2),
                    variance=variance, sigma=sigma,
                    quantiles=tuple(spot*exp(mu + z*sigma) for z in (-LIMIT, 0., LIMIT)),
                    probabilities=(down, flat, up))


def issue(prefix: tuple[Close, ...], source: str):
    """The fitting interface receives only the spot history through one close."""
    check_clock(prefix)
    window = prefix[-(WINDOW+1):]
    last = window[-1]
    info = digest([row.model_dump(mode="json") for row in window])
    available = 0
    for row in reversed(window):
        if row.spot is None:
            break
        available += 1
    reason = None
    if any(row.spot is None for row in window):
        reason = "missing_close"
    elif len(window) < WINDOW+1:
        reason = "warmup"
    else:
        r = [log(y.spot/x.spot) for x, y in zip(window, window[1:])]
        squares = [x*x for x in r]
        rolling = fsum(squares)/WINDOW
        ewma = fsum(squares[:5])/5
        for value in squares[5:]:
            ewma = DECAY*ewma+(1-DECAY)*value
        mean = fsum(r)/WINDOW
        if max(map(abs, r)) > .05:
            reason = "outside_domain"
        elif min(rolling, ewma) <= FLOOR:
            reason = "zero_variance"
    result = []
    for horizon in HORIZONS:
        models = ()
        why = reason
        if not why:
            if abs(horizon*mean) > .5:
                why = "outside_domain"
            else:
                a, b = horizon*rolling, horizon*ewma
                models = (distribution("rolling", last.spot, -a/2, a),
                          distribution("ewma", last.spot, -b/2, b),
                          distribution("drift", last.spot, horizon*mean, b))
        key = digest(["nifty-spot-minute-v1", source, info, horizon])
        result.append(Prediction(id=key, inputs=info, origin=len(prefix), issued=last.end, horizon=horizon,
                                 due=last.end+horizon*MINUTE, available=available, reason=why, estimates=models))
    return tuple(result)


DIRECTIONS = ("down", "flat", "up")


def classify(start, end):
    # Compare in price space so an exact price boundary is part of the flat class.
    first, last, band = Decimal(str(start)), Decimal(str(end)), Decimal(str(BAND))
    return "down" if last < first*(1-band) else "up" if last > first*(1+band) else "flat"


def outcomes(predictions: tuple[Prediction, ...], closes: tuple[Close, ...]):
    check_clock(closes)
    matches, summary = [], []
    for h in HORIZONS:
        eligible = [p for p in predictions if p.horizon == h and not p.reason]
        paired = []
        pending = 0
        for p in eligible:
            if p.due > closes[-1].end:
                pending += 1
                continue
            path = closes[p.origin-1:p.origin+h]
            if len(path) != h+1 or path[0].end != p.issued or path[-1].end != p.due:
                raise ValueError("Mismatched forecast clock")
            if any(row.spot is None for row in path):
                continue
            start, end = path[0].spot, path[-1].spot
            actual = log(end/start)
            rv = fsum(log(y.spot/x.spot)**2 for x, y in zip(path, path[1:]))
            direction = classify(start, end)
            losses = []
            for m in p.estimates:
                brier = fsum((prob - int(direction == label))**2
                             for label, prob in zip(DIRECTIONS, m.probabilities, strict=True))
                losses.append(Loss(model=m.model, brier=brier, qlike=log(m.variance)+rv/m.variance,
                                   error_log=actual-m.mean_log, covered=m.quantiles[0] <= end <= m.quantiles[-1]))
            match = Match(forecast=p.id, origin=p.origin, horizon=h, due=p.due, price=end, actual_log=actual,
                          realized_variance=rv, direction=direction, losses=tuple(losses))
            matches.append(match)
            paired.append((p, match))
        n = len(paired)
        for j, name in enumerate(MODELS):
            errors = [match.losses[j] for _, match in paired]
            summary.append(Metrics(
                model=name, horizon=h, eligible=len(eligible), pending=pending, scored=n,
                unmatched=len(eligible)-n-pending,
                brier=fsum(e.brier for e in errors)/n if n else None,
                qlike=fsum(e.qlike for e in errors)/n if n else None,
                mae_log=fsum(abs(e.error_log) for e in errors)/n if n else None,
                coverage=fsum(e.covered for e in errors)/n if n else None,
                bias_last_five=fsum(e.error_log for e in errors[-5:])/5 if n>=5 else None,
                forecast_share=tuple(fsum(p.estimates[j].probabilities[i] for p, _ in paired)/n
                                     for i in range(3)) if n else None,
                actual_share=tuple(fsum(m.direction == label for _, m in paired)/n
                                   for label in DIRECTIONS) if n else None))
    return tuple(matches), tuple(summary)
