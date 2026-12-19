"""Audit a closed prefix of a verified tape without writing to price history or accounts."""
import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from data import activity_path as path
from data.index_chain import Digest, Instant, Record
from evidence.storage import Store, canonical, digest
from monument import forecasts, price_momentum as price, replay_flow as flow, snapshots, tape
from monument.intraday import Bar, MINUTE, Model, YEAR

KIND = "monument_momentum_v1"


def future_contract(model):
    return f"SIM:NIFTY-FUT-{model.future_expiry:%Y%m%d}"


def identity():
    return digest(dict(files={p.name:digest(p.read_bytes()) for p in map(Path,(
        __file__,price.__file__,flow.__file__,path.__file__))}, parent=forecasts.identity()))


INSTALLED = identity()


class Request(Record):
    tape: Digest
    minute: int = Field(ge=1,le=60)
    scenario: path.Scenario


class Feature(Record):
    key: str
    inputs: str
    lookback: str
    units: str
    equation: str
    missing: str


def feature(key, inputs, lookback, units, equation, missing="Incomplete window"):
    return Feature(key=key,inputs=inputs,lookback=lookback,units=units,equation=equation,missing=missing)


CATALOGUE = (
    feature("simple / log","closes","h+1","return","P / P₀ − 1 and log(P / P₀), h = 1, 5, 15 or 30 min"),
    feature("slope / R²","closes","h+1","log/min, fraction","Regress log(Pᵢ/P₀) on i with intercept. R² is squared correlation.","Flat level gives no R²"),
    feature("score","closes","h+21","−1 to +1","tanh(log move / √(h × mean prior 20 squared log changes)), scale ends at t−h","Variance ≤ 10⁻¹⁶ or absolute log change > 5%"),
    feature("opening gap / intraday","assumed prior and session","since open","return","Open / prior close − 1 and current / open − 1"),
    feature("EMA / TWAP gap","close and 15 s marks","20 / session","return","P / average − 1. EMA seeds with 20-close mean then α = 2/21. TWAP weights each mark equally."),
    feature("RSI","point changes","14 + history","0–100","Wilder mean gain / (gain + loss) × 100. Seed 14 changes, α = 1/14. Flat = 50."),
    feature("TR / ATR","high, low, prior close","1 / 14","points","max(H−L, |H−C₀|, |L−C₀|) and simple mean of 14 TRs"),
    feature("Parkinson / width ratio","high and low","20","variance/min, ratio","Mean log²(H/L) / (4 log 2). Compare latest 10 squared ranges with prior 10.","Zero prior width gives no ratio"),
    feature("breakout","close and prior extremes","21","state","Strictly beyond previous 20 highs or lows. Ties inside."),
    feature("lag 1 / skew / excess","log changes","20","unitless","Lagged Pearson correlation and population central moments m₃ / m₂^1.5, m₄ / m₂² − 3","Degenerate variance"),
    feature("persistence / reversals","log changes","20","share, count","Same-sign share and opposite-sign count across adjacent nonzero pairs.","No nonzero pairs"),
    feature("ranges / pivot","prior HLC and current bars","prior, first 15, session","points","P = (H+L+C)/3. R1/S1 = 2P−L/H, R2/S2 = P ± range, R3 = H+2(P−L), S3 = L−2(H−P)."),
    feature("basis","matched futures and spot","1 / 2","points, annual fraction","F−S, one-minute change and (F/S−1)/T. ACT/365F from the last mark.","Nonpositive maturity"),
    feature("volume / VWAP","simulated counters","1, 5 / session","lots, points","Sum adjacent counter changes. VWAP = Σ(price × lots) / Σ lots.","No joining gaps or resets. VWAP stops at first invalid minute."),
    feature("RVOL / z / rank","prior same-slot samples","10 sessions","ratio, z, share","Volume / mean, centered over population SD, prior share ≤ current.","Insufficient prior history, zero mean or zero SD"),
    feature("price / OI","price, open interest","1 min","directions","Signs of paired price and OI changes. Activity only.","Missing endpoint"),
    feature("premium","selected CE / PE","2 / 3 closes","points, return","ΔP, ΔP / prior P, acceleration = ΔP − prior ΔP","Missing price"),
    feature("delta / gamma","frozen volatility, spot","last mark","per point","European spot sensitivities. Equivalent = ΔP / prior δ. Residual = ΔP − prior δ × ΔS.","Equivalent withheld if |prior δ| < 0.01"),
    feature("confirmation","spot, future, futures RVOL","5 min","state","Compare signed 5-minute scores. Require RVOL ≥ 1 for activity support.","Missing score or activity"),
)


class Observation(Record):
    minute: int
    end: Instant
    received: Instant
    inputs: Digest
    spot: price.Strength
    future: price.Strength
    basis: float
    basis_change: float | None
    annual_basis: float
    activity: tuple[flow.ActivityState,flow.ActivityState,flow.ActivityState]
    premiums: tuple[flow.Premium,flow.Premium]
    confirmation: Literal["warmup","price_unavailable","activity_unavailable","mixed","thin","positive","negative"]


class Study(Record):
    version: Literal[1] = 1
    classification: Literal["synthetic-activity"] = "synthetic-activity"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    execution: Literal["disabled"] = "disabled"
    source: Digest
    request: Request
    as_of: Instant
    anchor: Digest
    model: Model
    spot_levels: price.Levels
    future_levels: price.Levels
    catalogue: tuple[Feature,...] = CATALOGUE
    history: tuple[Observation,...]


class View(Record):
    id: Digest
    body: Study


class Evidence(Record):
    activity: path.Inputs
    bars: tuple[Bar,...]
    study: Study


def confirm(a,b,relative):
    if "warmup" in (a.reason,b.reason):
        return "warmup"
    if a.reason or b.reason:
        return "price_unavailable"
    if relative is None:
        return "activity_unavailable"
    if a.score*b.score<=0:
        return "mixed"
    return "thin" if relative<1 else "positive" if a.score>0 else "negative"


def observe(bars, model, activity):
    if (not bars or model.start!=activity.start or max(activity.spot.as_of,activity.future.as_of)>=model.start
            or tuple(s.stream for s in activity.series)!=path.STREAMS
            or tuple(s.contract for s in activity.series)!=(future_contract(model),model.call,model.put)
            or tuple(s.expiry for s in activity.series)!=(model.future_expiry,model.expiry,model.expiry)):
        raise ValueError("Mismatched activity or expiry")
    prefix = digest([model.model_dump(mode="json"),activity.spot.model_dump(mode="json"),
                     activity.future.model_dump(mode="json"),
                     [[s.contract,s.initial_oi] for s in activity.series]])
    states = [flow.states(s,bars) for s in activity.series]
    premiums = [flow.premiums(side,bars,model) for side in ("CE","PE")]
    previous,spot,future = None,[],[]
    for n,bar in enumerate(bars,1):
        if (bar.start!=model.start+(n-1)*MINUTE or bar.end!=bar.start+MINUTE or not bar.spot or not bar.future
                or bar.end>=min(model.expiry,model.future_expiry)):
            raise ValueError("Invalid underlying or session clock")
        receipts = []
        for key in ("spot","future","CE","PE"):
            c = getattr(bar,key)
            if c:
                if c.last_event!=bar.end-path.STEP or not c.last_event<=c.received<=bar.end:
                    raise ValueError("Bar mark or receipt clock mismatch")
                receipts.append(c.received)
        current = tuple(next(state) for state in states)
        points = [s.points[4*n-4:4*n] for s in activity.series]
        for stream,group in zip(path.STREAMS,points,strict=True):
            candle = getattr(bar,stream)
            if group[-1] and (not candle or group[-1].price!=candle.last):
                raise ValueError("Counter and tape close disagree")
        receipts.extend(p.received for group in points for p in group if p)
        prefix = digest([prefix,bar.model_dump(mode="json"),
                         [[p.model_dump(mode="json") if p else None for p in group] for group in points],
                         [[[h.start.isoformat(),h.available.isoformat(),h.lots[n-1]] for h in s.prior] for s in activity.series]])
        spot.append(bar.spot)
        future.append(bar.future)
        a,b = price.strength(spot,activity.spot),price.strength(future,activity.future)
        basis = bar.future.last-bar.spot.last
        years = (model.future_expiry-bar.future.last_event).total_seconds()/YEAR
        yield Observation(minute=n,end=bar.end,received=max(receipts),inputs=prefix,spot=a,future=b,
            basis=basis,basis_change=basis-previous if previous is not None else None,
            annual_basis=(bar.future.last/bar.spot.last-1)/years,activity=current,
            premiums=tuple(next(side) for side in premiums),confirmation=confirm(a.moves[1],b.moves[1],current[0].five.relative))
        previous = basis


def calculate(req, saved):
    if saved.id!=req.tape or identity()!=INSTALLED or saved.body.source!=tape.INSTALLED:
        raise ValueError("Mismatched tape or source")
    b = saved.body
    m = b.model
    bars = b.series.minutes[:req.minute]
    if len(bars)!=req.minute:
        raise ValueError("Incomplete tape prefix")
    inputs = path.generate(m.start,b.samples[:4*req.minute],(future_contract(m),m.call,m.put),
                           (m.future_expiry,m.expiry,m.expiry),req.scenario)
    history = tuple(observe(bars,m,inputs))
    study = Study(source=INSTALLED,request=req,as_of=bars[-1].end,anchor=b.request.anchor,model=m,
                  spot_levels=price.pivots(inputs.spot),future_levels=price.pivots(inputs.future),history=history)
    return Evidence(study=study,activity=inputs,bars=bars)


def build(db, req):
    data = db.get(req.tape,tape.KIND)
    if snapshots.identity()!=snapshots.INSTALLED:
        raise ValueError("Mismatched snapshot implementation")
    verified = tape.verified(canonical(dict(id=req.tape,body=data)).encode())
    return calculate(req,verified)


def create(db: Store,req: Request):
    evidence = build(db,req)
    key = forecasts.persist(db,KIND,evidence)
    return View(id=key,body=evidence.study)


def checked(db,key):
    saved = Evidence.model_validate_json(canonical(db.get(key,KIND)))
    rebuilt = build(db,saved.study.request)
    if forecasts.key_for(KIND,rebuilt)!=key:
        raise ValueError("Mismatched activity")
    return rebuilt


def read(db,key):
    return View(id=key,body=checked(db,key).study)


def serialize(evidence):
    return canonical(dict(id=forecasts.key_for(KIND,evidence),body=evidence.model_dump(mode="json"))).encode()


def export(db,key):
    return serialize(checked(db,key))


def replay(raw, paired):
    if len(raw)>2_000_000 or len(paired)>2_000_000:
        raise ValueError("Oversized evidence")
    try:
        req = Request.model_validate_json(canonical(json.loads(raw)["body"]["study"]["request"]))
    except (KeyError,TypeError,RecursionError) as exc:
        raise ValueError("Invalid momentum evidence") from exc
    rebuilt = calculate(req,tape.replay(paired))
    if serialize(rebuilt)!=raw:
        raise ValueError("Invalid momentum study")
    return rebuilt.study


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study",type=Path)
    parser.add_argument("tape",type=Path)
    args = parser.parse_args()
    try:
        with args.study.open("rb") as a, args.tape.open("rb") as b:
            item = replay(a.read(2_000_001),b.read(2_000_001))
    except (TypeError,KeyError,ValueError,RecursionError,OSError):
        parser.error("Invalid momentum evidence or tape")
    print(json.dumps(dict(verified=True,tape=item.request.tape,minute=item.request.minute,
                          execution=item.execution,scenario=item.request.scenario,signal=item.signal)))
