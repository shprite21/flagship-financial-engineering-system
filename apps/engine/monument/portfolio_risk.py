"""Offline portfolio-risk envelope for simultaneous synthetic NIFTY long options."""

import argparse
import json
from math import fsum
from pathlib import Path

from pydantic import Field, model_validator

from data.index_chain import Identifier, Record
from evidence.json_cli import remove_record_terminator
from evidence.storage import canonical, digest
from qresearch import multileg_scenarios as scenarios
from qresearch.multileg_scenarios import D, Leg, price, read


class Sleeve(Record):
    strategy: Identifier
    contracts: tuple[Identifier, ...] = Field(min_length=1, max_length=12)


class Limits(Record):
    available_cash_inr: float = Field(ge=0, le=10**10)
    max_debit_at_risk_inr: float = Field(ge=0, le=10**10)
    max_sleeve_debit_inr: float = Field(ge=0, le=10**10)
    max_gross_delta_units: float = Field(ge=0, le=10**10)
    max_abs_net_delta_units: float = Field(ge=0, le=10**10)
    max_gamma_units_per_point: float = Field(ge=0, le=10**10)
    max_vega_inr_per_vol_point: float = Field(ge=0, le=10**10)
    max_stress_loss_inr: float = Field(ge=0, le=10**10)


class Request(Record):
    portfolio: scenarios.Request
    sleeves: tuple[Sleeve, ...] = Field(min_length=1, max_length=12)
    limits: Limits

    @model_validator(mode="after")
    def compatible(self):
        p = self.portfolio
        if any(leg.lots <= 0 for leg in p.legs):
            raise ValueError("The long-only debit envelope does not model margin for short legs")
        ids = [x for sleeve in self.sleeves for x in sleeve.contracts]
        if (len({s.strategy for s in self.sleeves}) != len(self.sleeves)
                or len(ids) != len(set(ids)) or set(ids) != {l.contract for l in p.legs}):
            raise ValueError("Every unique contract must be assigned to exactly one unique sleeve")
        if not (min(p.spots) < p.spot < max(p.spots) and min(p.iv_shocks) < 0 < max(p.iv_shocks)):
            raise ValueError("Stress grid must straddle spot and volatility in both directions")
        if (p.horizon - p.as_of).total_seconds() > 86_400:
            raise ValueError("Portfolio grid is a short-horizon stress, at most 24 hours")
        return self


def spot_slice_minimum(p, shock):
    """A long-only portfolio is convex in spot for fixed vol/carry/time."""
    def right_delta(spot):
        def leg_delta(leg):
            if leg.expiry != p.horizon:
                return price(p, leg, p.horizon, spot, shock).delta
            if leg.side == "CE":
                return float(spot >= leg.strike)
            return -float(spot < leg.strike)
        return fsum(leg.units * leg_delta(leg) for leg in p.legs)

    lo, hi = min(p.spots), max(p.spots)
    if right_delta(lo) >= 0:
        return lo
    if right_delta(hi) < 0:
        return hi
    # Locate the nearest representable point where the right derivative is
    # nonnegative; also catches the upward kink of an option settling now.
    for _ in range(60):
        mid = (lo + hi) / 2
        if mid in (lo, hi):
            break
        if right_delta(mid) < 0:
            lo = mid
        else:
            hi = mid
    return hi


def stress_envelope(p, grids, debit):
    def marked_after_fees(spot, shock):
        values = []
        for leg in p.legs:
            mark = (float(scenarios.intrinsic(leg, D(spot))) if leg.expiry == p.horizon
                    else price(p, leg, p.horizon, spot, shock).price)
            values.append(mark * leg.units)
        return fsum(values) - float(debit)

    points = {(row["spot"], row["iv_shock"]) for row in grids}
    points.update((spot_slice_minimum(p, shock), shock) for shock in p.iv_shocks)
    pnl, spot, shock = min((marked_after_fees(spot, shock), spot, shock) for spot, shock in points)
    return {"spot": spot, "iv_shock_absolute": shock, "marked_pnl_after_fee_reserve_inr": pnl,
            "evaluated_points": len(points)}

def evaluate(req: Request):
    p, limits = req.portfolio, req.limits
    base = scenarios.evaluate(p)
    positions = {}
    total_entry = D(0)
    reserved_exit = D(p.fee_inr_per_leg) * len(p.legs)
    measures = ("delta", "gamma", "vega_pct", "theta_day", "rho_pct")
    for leg in p.legs:
        quoted_debit = D(leg.ask) * leg.units
        entry = quoted_debit + D(p.fee_inr_per_leg)
        total_entry += entry
        mark = price(p, leg, p.as_of, p.spot, 0.)
        positions[leg.contract] = {
            "signed_units": leg.units,
            "premium_inr": float(quoted_debit),
            "entry_cash_required_inr": float(entry),
            "greeks": {k: None if getattr(mark, k) is None else leg.units * getattr(mark, k)
                       for k in measures},
        }
    sleeves = {}
    for sleeve in req.sleeves:
        cash = sum(D(l.ask) * l.units + 2 * D(p.fee_inr_per_leg)
                   for l in p.legs if l.contract in sleeve.contracts)
        sleeves[sleeve.strategy] = {"contracts": list(sleeve.contracts),
                                     "debit_at_risk_inr": float(cash)}
    net = base["body"]["as_of_greeks"]
    gross_delta = fsum(abs(v["greeks"]["delta"]) for v in positions.values())
    total_debit = total_entry + reserved_exit
    adverse = stress_envelope(p, base["body"]["scenarios"], total_debit)
    stressed_pnl = adverse["marked_pnl_after_fee_reserve_inr"]
    checks = {}

    def check(name, observed, cap, compare=None):
        checks[name] = {"observed": observed, "limit": cap,
                        "passes": observed is not None and (
                            compare if compare is not None else observed <= cap)}

    check("cash_including_exit_fee_reserve", float(total_debit), limits.available_cash_inr,
          total_debit <= D(limits.available_cash_inr))
    check("absolute_debit_at_risk", float(total_debit), limits.max_debit_at_risk_inr,
          total_debit <= D(limits.max_debit_at_risk_inr))
    for strategy, sleeve in sleeves.items():
        check("sleeve:" + strategy, sleeve["debit_at_risk_inr"], limits.max_sleeve_debit_inr)
    check("gross_delta_units", gross_delta, limits.max_gross_delta_units)
    check("absolute_net_delta_units", abs(net["delta"]), limits.max_abs_net_delta_units)
    check("gamma_units_per_point", net["gamma"], limits.max_gamma_units_per_point)
    check("vega_inr_per_vol_point", net["vega_pct"], limits.max_vega_inr_per_vol_point)
    check("joint_stress_loss_inr", max(0., -stressed_pnl), limits.max_stress_loss_inr)
    blockers = [name for name, flag in checks.items() if not flag["passes"]]
    body = {
        "schema": 1,
        "classification": p.classification,
        "verdict": "BLOCKED" if blockers else "PASS_FIXTURE_ONLY",
        "execution": "disabled",
        "signal": "NO SIGNAL",
        "input": req.model_dump(mode="json"),
        "source_sha256": digest(Path(__file__).read_bytes()),
        "scenario_artifact_id": base["id"],
        "positions": positions,
        "sleeves": sleeves,
        "entry_cash_required_inr": float(total_entry),
        "exit_fee_reserve_inr": float(reserved_exit),
        "uncommitted_cash_after_reserve_inr": float(D(limits.available_cash_inr) - total_debit),
        "net_greeks": net,
        "worst_scenario": adverse,
        "scenario_count": len(base["body"]["scenarios"]),
        "checks": checks,
        "blockers": blockers,
        "limitations": [
            "Synthetic research only. No existing holdings, quote feasibility, risk approval or orders.",
            "Debits are not netted or credited against scenarios. Per-leg entry and exit fees reserved.",
            "Common spot/IV shock grid uses theoretical survivor marks, no probability or guarantee.",
            "Greeks are local model sensitivities, not execution or margin estimates.",
        ],
    }
    return {"id": digest(body), "body": body}


def example():
    p = scenarios.example("ratio")
    ce = Leg.model_validate(p.legs[0].model_dump() | {"contract": "SIM-CE", "bid": 287., "ask": 290.})
    pe = Leg.model_validate(p.legs[1].model_dump() | {"contract": "SIM-PE", "side": "PE", "lots": 1, "bid": 315., "ask": 318.})
    p = scenarios.Request.model_validate(p.model_dump() | {
        "legs": (ce.model_dump(), pe.model_dump()),
        "horizon": p.as_of + (p.horizon - p.as_of) / 28,
    })
    return Request(portfolio=p,
                   sleeves=(Sleeve(strategy="TREND", contracts=(ce.contract,)),
                            Sleeve(strategy="DEFENSIVE", contracts=(pe.contract,))),
                   limits=Limits(available_cash_inr=45_000., max_debit_at_risk_inr=40_000.,
                                 max_sleeve_debit_inr=22_000., max_gross_delta_units=100.,
                                 max_abs_net_delta_units=65., max_gamma_units_per_point=1.,
                                 max_vega_inr_per_vol_point=2_000., max_stress_loss_inr=10_000.))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--example", action="store_true")
    mode.add_argument("--input", type=Path)
    mode.add_argument("--verify", type=Path)
    args = parser.parse_args()
    try:
        if args.verify:
            raw = read(args.verify, 2_000_000)
            doc = json.loads(raw)
            computed = evaluate(Request.model_validate_json(canonical(doc["body"]["input"])))
            if canonical(computed).encode() != remove_record_terminator(raw):
                raise ValueError("Artifact or source does not match canonical replay")
            print(canonical({"id": computed["id"], "verified": True, "execution": "disabled"}))
        else:
            req = example() if args.example else Request.model_validate_json(read(args.input, 65_536))
            print(canonical(evaluate(req)))
    except (OSError, TypeError, KeyError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
