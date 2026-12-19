"""Offline synthetic NIFTY multi-leg payoff and first-expiry scenario calculator."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from math import fsum
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from data.index_chain import Identifier, Instant, Price, Record
from evidence.json_cli import remove_record_terminator
from evidence.storage import canonical, digest
from qresearch.index_options import european

YEAR = 365 * 86400
D = lambda x: Decimal(str(x))


class Leg(Record):
    contract: Identifier
    expiry: Instant
    strike: Price
    side: Literal["CE", "PE"]
    lots: int = Field(ge=-100, le=100)
    lot_size: int = Field(gt=0, le=10000)
    multiplier: int = Field(default=1, gt=0, le=100)
    tick: Price
    bid: Price
    ask: Price
    iv: float = Field(gt=0, le=5)

    @model_validator(mode="after")
    def valid_leg(self):
        if not self.lots or self.bid >= self.ask or any(D(x) % D(self.tick) for x in (self.bid, self.ask)):
            raise ValueError("Need signed whole lots and a positive, uncrossed on-tick book")
        return self

    @property
    def units(self):
        return self.lots * self.lot_size * self.multiplier


class Request(Record):
    underlying: Literal["NIFTY50"] = "NIFTY50"
    classification: Literal["synthetic-scenario"] = "synthetic-scenario"
    as_of: Instant
    horizon: Instant
    spot: Price
    rate: float = Field(default=.06, ge=-.2, le=1)
    dividend: float = Field(default=.01, ge=-.2, le=1)
    fee_inr_per_leg: float = Field(default=20., ge=0., le=10000.)
    legs: tuple[Leg, ...] = Field(min_length=1, max_length=12)
    spots: tuple[Price, ...] = Field(min_length=1, max_length=120)
    iv_shocks: tuple[float, ...] = Field(default=(0.,), min_length=1, max_length=10)

    @model_validator(mode="after")
    def bounds(self):
        earliest = min(leg.expiry for leg in self.legs)
        if not self.as_of < self.horizon <= earliest:
            raise ValueError("Horizon must be after as-of and at or before first expiry")
        if (len(set(self.spots)) != len(self.spots) or len(set(self.iv_shocks)) != len(self.iv_shocks)
                or any(abs(s) > 1 for s in self.iv_shocks)):
            raise ValueError("Duplicate or out-of-range scenarios")
        if any(not 0 < l.iv + s <= 5 for l in self.legs for s in self.iv_shocks if l.expiry > self.horizon):
            raise ValueError("Shock creates invalid volatility on a surviving leg")
        if (len({l.contract for l in self.legs}) != len(self.legs)
                or len({(l.side,l.strike,l.expiry) for l in self.legs}) != len(self.legs)):
            raise ValueError("Combine duplicate legs before evaluation")
        if max(l.expiry for l in self.legs) - self.as_of > timedelta(days=3650):
            raise ValueError("Expiry outside numerical domain")
        return self


def intrinsic(leg, spot):
    return max(Decimal(0), (spot-D(leg.strike)) if leg.side=="CE" else (D(leg.strike)-spot))


def entry(legs):
    return -sum(l.units * D(l.ask if l.units>0 else l.bid) for l in legs)


def expiry_profile(legs, cash):
    # Exact piecewise-linear structure over all non-negative spot values.
    knots = sorted({Decimal(0), *(D(leg.strike) for leg in legs)})
    values = [cash + sum(leg.units * intrinsic(leg, k) for leg in legs) for k in knots]
    slope = sum(leg.units for leg in legs if leg.side=="CE")
    zeros = {x for x,v in zip(knots,values,strict=True) if v==0}
    flat = []
    for x0,x1,y0,y1 in zip(knots[:-1],knots[1:],values[:-1],values[1:],strict=True):
        if y0*y1 < 0:
            zeros.add(x0-y0*(x1-x0)/(y1-y0))
        elif y0==y1==0:
            flat.append([float(x0),float(x1)])
    if values[-1]*slope < 0:
        zeros.add(knots[-1]-values[-1]/slope)
    elif values[-1]==slope==0:
        flat.append([float(knots[-1]),None])
    return dict(minimum_pnl_inr=None if slope<0 else float(min(values)),
                maximum_pnl_inr=None if slope>0 else float(max(values)),
                unbounded_loss=slope<0, unbounded_gain=slope>0, upper_spot_slope=slope,
                max_loss_inr=None if slope<0 else float(max(Decimal(0),-min(values))),
                breakeven_points=[float(z) for z in sorted(zeros)], zero_intervals=flat,
                knots=[{"spot":float(x),"pnl_inr":float(y)} for x,y in zip(knots,values,strict=True)])


def price(req, leg, instant, spot, shock):
    t=(leg.expiry-instant).total_seconds()/YEAR
    return european(spot,leg.strike,t,req.rate,leg.iv+shock,leg.side,dividend=req.dividend)


def evaluate(req: Request):
    gross = entry(req.legs)
    fees = D(req.fee_inr_per_leg)*len(req.legs)
    net = gross-fees
    rows = []
    for spot in req.spots:
        for shock in req.iv_shocks:
            lines = []
            for leg in req.legs:
                settled = leg.expiry==req.horizon
                per_unit = float(intrinsic(leg,D(spot))) if settled else price(req,leg,req.horizon,spot,shock).price
                lines.append(dict(contract=leg.contract, source="intrinsic" if settled else "theoretical-survivor",
                                  unit_value=per_unit,value_inr=per_unit*leg.units))
            rows.append(dict(spot=spot,iv_shock=shock,legs=lines,
                             marked_pnl_inr=float(net)+fsum(x["value_inr"] for x in lines)))
    per_leg = [price(req,leg,req.as_of,req.spot,0.) for leg in req.legs]
    greeks = {}
    for name in ("delta","gamma","theta_day","vega_pct","rho_pct"):
        numbers = [getattr(r,name) for r in per_leg]
        greeks[name] = None if any(x is None for x in numbers) else fsum(
            v * l.units for v,l in zip(numbers,req.legs,strict=True))
    same = len({l.expiry for l in req.legs})==1
    body=dict(schema=1,source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
              pricing_sha256={p.name:sha256(p.read_bytes()).hexdigest() for p in (
                  Path(__file__).with_name("index_options.py"),Path(__file__).with_name("options.py"))},
              classification=req.classification,signal="NO SIGNAL",execution="disabled",
              input=req.model_dump(mode="json"),signed_units=[l.units for l in req.legs],
              gross_entry_cash_inr=float(gross),entry_fees_inr=float(fees),net_entry_cash_inr=float(net),
              as_of_greeks=greeks,terminal_payoff=expiry_profile(req.legs,net) if same else None,
              scenarios=rows,short_legs=any(l.units<0 for l in req.legs),
              limitations=["Research only; all input quotes must be synthetic.",
                           "Buys at ask, sells at bid; a leg fee is charged at entry.",
                           "Remaining legs are theoretical marks, not executable exits.",
                           "No margin, simultaneous execution, broker quote, assignment or live signal."])
    return {"id":digest(body),"body":body}


def example(name):
    now=datetime(2026,12,16,6,tzinfo=timezone.utc)
    near=now+timedelta(days=7)
    far=near+timedelta(days=21)
    leg=dict(side="CE", strike=25000., lot_size=65, tick=.05, iv=.2)
    if name=="calendar":
        a=Leg(contract="SIM-NEAR",expiry=near,lots=-1,bid=99.,ask=100.,**leg)
        b=Leg(contract="SIM-FAR",expiry=far,lots=1,bid=198.,ask=200.,**leg)
    elif name=="ratio":
        a=Leg(contract="SIM-LONG",expiry=near,lots=1,bid=99.,ask=100.,**leg)
        b=Leg(contract="SIM-SHORT",expiry=near,lots=-2,bid=60.,ask=61.,**(leg|{"strike":25100.}))
    else:
        raise ValueError("Unrecognized example")
    return Request(as_of=now,horizon=near,spot=25000.,legs=(a,b),
                   spots=(24500.,25000.,25100.,26000.),iv_shocks=(-.05,0.,.05))


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--example",choices=("calendar","ratio"))
    modes.add_argument("--input",type=Path)
    modes.add_argument("--verify",type=Path)
    args=parser.parse_args()
    try:
        if args.verify:
            import json
            raw = read(args.verify,1_000_000)
            saved = json.loads(raw)
            req = Request.model_validate_json(canonical(saved["body"]["input"]))
            if canonical(evaluate(req)).encode() != remove_record_terminator(raw):
                raise ValueError("Artifact or source no longer matches")
            print(canonical(dict(id=saved["id"],verified=True,execution="disabled")))
        else:
            req = example(args.example) if args.example else Request.model_validate_json(read(args.input,65_536))
            print(canonical(evaluate(req)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


def read(path,limit):
    with path.open("rb") as f:
        raw=f.read(limit+1)
    if len(raw)>limit:
        raise ValueError("Scenario file exceeds the allowed size")
    return raw


if __name__=="__main__":
    main()
