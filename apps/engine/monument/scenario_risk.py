"""Synthetic one-lot CE/PE scenario economics from a frozen decision-ranking issue."""
from datetime import timedelta
from decimal import Decimal, ROUND_FLOOR
from fractions import Fraction
from math import exp, fsum, sqrt
from pathlib import Path
import platform
from statistics import pstdev
from typing import Literal

import numpy as np
from pydantic import Field

from data.index_chain import Cycle, Digest, Identifier, Instant, Record
from evidence.storage import canonical, digest
from monument import candidate_rank as rank, decisions, forecast, intraday, snapshots, tape
from qresearch import index_options

KIND = "monument_candidate_scenario_risk_v1"
ALPHA = Fraction(95,100)
IV_MIN = .01
SPOT_SIGMA_GRID = (-2.,0.,2.)
IV_POINT_GRID = (-.015,0.,.015)


def identity():
    return digest(dict(
        service=digest(Path(__file__).read_bytes()), ranking=rank.identity(),
        pricing=digest(Path(index_options.__file__).read_bytes()),
        python=platform.python_version(), numpy=np.__version__,
    ))


INSTALLED = identity()


class Settings(Record):
    seed: int = Field(default=41913,ge=0,le=2**32-1)
    paths: Literal[256,1024,4096] = 1024
    iv_std_at_15_minutes: float = Field(default=.01,ge=0,le=.05)
    spot_iv_correlation: float = Field(default=-.35,ge=-1,le=1)


class Summary(Record):
    paths: int
    mean_net_inr: float
    standard_deviation_inr: float
    modeled_probability_positive: float
    modeled_probability_flat: float
    loss_var95_inr: float
    loss_es95_inr: float
    best_net_inr: float
    worst_net_inr: float
    loss_floor_inr: float
    iv_floor_count: int
    outcome_sha256: Digest


class Scenario(Record):
    spot_z: float
    iv_shock_points: float
    spot: float
    annual_iv: float
    remaining_years: float
    model_exit_bid_inr_per_unit: float
    model_net_inr: float


class Horizon(Record):
    minutes: int
    due: Instant
    reasons: tuple[str,...]
    summary: Summary | None
    grid: tuple[Scenario,...]
    iv_noise_std: float


class Candidate(Record):
    contract: Identifier
    cycle: Cycle
    side: decisions.Side
    strike: float
    expiry: Instant
    rank_reasons: tuple[str,...]
    illustrative_rank: int | None
    one_lot_cash_units: int | None
    stressed_entry_debit_with_roundtrip_fees_inr: float | None
    horizons: tuple[Horizon,...]


class Report(Record):
    classification: Literal["synthetic-scenario-economics"] = "synthetic-scenario-economics"
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    source: Digest
    rank_issue: Digest
    issue_cutoff: Instant
    settings: Settings
    candidates: tuple[Candidate,...] = Field(min_length=2,max_length=2*rank.MAX_GROUPS)
    cash_net_inr: Literal[0] = 0
    cash_loss_var95_inr: Literal[0] = 0
    cash_loss_es95_inr: Literal[0] = 0
    assumptions: tuple[str,...] = (
        "Spot model is the synthetic trailing-close EWMA log distribution, not a market calibration.",
        "IV noise is a user-declared absolute annual-volatility assumption; correlation is not estimated.",
        "Horizon scenarios share normalized draws for comparison, not a jointly simulated spot/IV path.",
        "Exit is a model bid less one adverse tick with a zero floor; this is never a recorded fill.",
        "Entry is frozen ask plus one tick; both flat fees are modeled, not a live fee schedule.",
        "Financing, liquidation impact, venue queue, exercise and account risk are not simulated.",
        "Positive probability, VaR and ES are conditional on this synthetic model only.",
    )


class Package(Record):
    id: Digest
    body: Report


def money(value_in_paise):
    return value_in_paise/100


def exact_paise(value):
    n = Decimal(str(value))*100
    if n!=n.to_integral_value():
        raise ValueError("Synthetic quote or tick does not reconcile to INR paise")
    return int(n)


def entry_cost(leg, quote):
    return ((exact_paise(quote.ask)+exact_paise(leg.instrument.tick)*decisions.STRESS_TICKS)
            *decisions.cash_quantity(leg)+2*decisions.FEE_PAISE)


def price_exit(leg, terms, spot, annual_iv, years):
    i = leg.instrument
    fair = index_options.european(spot,i.strike,years,terms.rate,annual_iv,i.side,
                                 dividend=terms.dividend).price
    tick = Decimal(str(i.tick))
    tick_index = int(decisions.snap_tick(fair,tick,ROUND_FLOOR))
    return max(0,tick_index-leg.anchor_half_ticks-decisions.STRESS_TICKS)*exact_paise(i.tick)


def var_es(losses, alpha=ALPHA):
    """Empirical signed loss VaR and quantile-integral ES, including fractional tail mass."""
    if not losses or not 0 < alpha < 1:
        raise ValueError("Need a nonempty loss distribution and 0 < alpha < 1")
    ordered = sorted(losses)
    a,b = alpha.numerator,alpha.denominator
    n = len(ordered)
    var_index = (a*n+b-1)//b-1
    mass = (b-a)*n
    whole,remainder = divmod(mass,b)
    numerator = b*sum(ordered[n-whole:])
    if remainder:
        numerator += remainder*ordered[n-whole-1]
    return ordered[var_index], Fraction(numerator,mass)


def summarize(pnls, cost, clipped):
    if not pnls or min(pnls)<-cost:
        raise ValueError("Synthetic long-option P&L exceeds its entry-cost loss floor")
    n = len(pnls)
    var,es = var_es([-p for p in pnls])
    return Summary(
        paths=n, mean_net_inr=money(fsum(pnls)/n),standard_deviation_inr=money(pstdev(pnls)),
        modeled_probability_positive=sum(p>0 for p in pnls)/n,
        modeled_probability_flat=sum(p==0 for p in pnls)/n,
        loss_var95_inr=money(var),loss_es95_inr=float(es/100),
        best_net_inr=money(max(pnls)),worst_net_inr=money(min(pnls)),loss_floor_inr=-money(cost),
        iv_floor_count=clipped,outcome_sha256=digest(pnls),
    )


def scenarios(leg, terms, quote, spot, p, z_spot, z_vol, s):
    entry = entry_cost(leg,quote)
    n = decisions.cash_quantity(leg)
    years = (leg.instrument.expiry-p.due).total_seconds()/intraday.YEAR
    estimate = next(e for e in p.estimates if e.model=="ewma")
    std_iv = s.iv_std_at_15_minutes*sqrt(p.horizon/15)
    def model(spot_z, iv_shock):
        x = spot*exp(estimate.mean_log+estimate.sigma*spot_z)
        v = max(IV_MIN,leg.iv+iv_shock)
        bid = price_exit(leg,terms,x,v,years)
        return x,v,bid,bid*n-entry
    grid = []
    for z in SPOT_SIGMA_GRID:
        for move in IV_POINT_GRID:
            x,v,bid,net = model(z,move)
            grid.append(Scenario(spot_z=z,iv_shock_points=move*100,spot=x,annual_iv=v,
                                 remaining_years=years,model_exit_bid_inr_per_unit=money(bid),model_net_inr=money(net)))
    pnls,clipped = [],0
    for z,w in zip(z_spot,z_vol,strict=True):
        shock = std_iv*float(w)
        clipped += int(leg.iv+shock<IV_MIN)
        *_,net = model(float(z),shock)
        pnls.append(net)
    return tuple(grid),summarize(pnls,entry,clipped)


def evaluate(frozen: rank.Package, config: Settings) -> Package:
    if (frozen.review is not None or frozen.book.source != rank.INSTALLED or identity() != INSTALLED or
            decisions.key(rank.ISSUE_KIND,frozen.book) != frozen.id):
        raise ValueError("Require an unchanged frozen candidate rank issue")
    common = next((group.issue for group in frozen.book.pairs if group.issue is not None),None)
    by_horizon = {p.horizon:p for p in forecast.issue(common.closes,decisions.INSTALLED)} if common else {}
    rng = np.random.Generator(np.random.PCG64(config.seed))
    a,b = rng.standard_normal((2,config.paths))
    rho = config.spot_iv_correlation
    v = rho*a+sqrt(max(0.,1-rho*rho))*b
    rows = []
    if len(frozen.book.candidates)!=2*len(frozen.book.pairs):
        raise ValueError("The frozen issue is missing rank rows")
    for j,group in enumerate(frozen.book.pairs):
        issue = group.issue
        if issue is not None and (issue.closes!=common.closes or issue.cutoff!=frozen.book.cutoff):
            raise ValueError("Frozen candidates differ in information clocks")
        for i,contract in enumerate(group.contracts):
            admitted = frozen.book.candidates[2*j+i]
            if admitted.contract!=contract:
                raise ValueError("Frozen row identity differs")
            leg = issue.terms.legs[i] if issue is not None else None
            c = issue.legs[i] if issue is not None else None
            quote = c.quote if c is not None else None
            invalid = (group.reasons if issue is None else
                       decisions.available(leg,quote,frozen.book.cutoff,at_issue=True))
            if not invalid and quote is None:
                raise ValueError("Rank row quotes are inconsistent")
            frames = []
            for h in forecast.HORIZONS:
                p = by_horizon.get(h)
                due = frozen.book.cutoff+h*timedelta(minutes=1)
                reasons = list(invalid)
                if p is None:
                    reasons.append("common_forecast_unavailable")
                elif p.reason:
                    reasons.append(p.reason)
                if leg is not None:
                    ins = leg.instrument
                    if due >= min(ins.expiry,ins.last_trade,ins.valid_until,ins.known_until or ins.valid_until):
                        reasons.append("contract_unavailable_at_horizon")
                grid,sample = ((),None) if reasons else scenarios(leg,issue.terms,quote,
                                                             issue.closes[-1].spot,p,a,v,config)
                frames.append(Horizon(
                    minutes=h,due=due,reasons=tuple(dict.fromkeys(reasons)),summary=sample,grid=grid,
                    iv_noise_std=config.iv_std_at_15_minutes*sqrt(h/15),
                ))
            rows.append(Candidate(
                contract=contract,cycle=admitted.cycle,side=admitted.side,strike=admitted.strike,
                expiry=admitted.expiry,rank_reasons=admitted.reasons,illustrative_rank=admitted.illustrative_rank,
                one_lot_cash_units=decisions.cash_quantity(leg) if leg is not None else None,
                stressed_entry_debit_with_roundtrip_fees_inr=money(entry_cost(leg,quote))
                if not invalid else None,horizons=tuple(frames),
            ))
    report = Report(source=INSTALLED,rank_issue=frozen.id,issue_cutoff=frozen.book.cutoff,
                    settings=config,candidates=tuple(rows))
    return Package(id=decisions.key(KIND,report),body=report)


def verified_issue(rank_file,tape_file,companion_file):
    issue = rank.load_package(rank_file)
    if issue.review is not None:
        raise ValueError("Use the frozen issue export, not the outcome review")
    ev = tape.replay(rank.bounded_read(tape_file,2_000_000)).body
    companion = snapshots.replay(rank.bounded_read(companion_file,8_000_000))
    if rank.freeze(ev,companion,issue.book.minute)!=issue:
        raise ValueError("Frozen rank issue does not replay against these inputs")
    return issue


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_subparsers(dest="command",required=True)
    for name in ("build","verify"):
        p = mode.add_parser(name)
        p.add_argument("--rank",required=True,type=Path)
        p.add_argument("--tape",required=True,type=Path)
        p.add_argument("--companion",required=True,type=Path)
        if name=="build":
            p.add_argument("--paths",default=1024,type=int,choices=[256,1024,4096])
            p.add_argument("--seed",default=41913,type=int)
            p.add_argument("--iv-std",default=.01,type=float)
            p.add_argument("--rho",default=-.35,type=float)
            p.add_argument("--output",required=True,type=Path)
        else:
            p.add_argument("--report",required=True,type=Path)
    args = parser.parse_args()
    try:
        issue = verified_issue(args.rank,args.tape,args.companion)
        if args.command=="build":
            config = Settings(paths=args.paths,seed=args.seed,iv_std_at_15_minutes=args.iv_std,
                              spot_iv_correlation=args.rho)
            item = evaluate(issue,config)
            with args.output.open("xb") as f:
                f.write(canonical(item.model_dump(mode="json")).encode())
        else:
            raw = rank.bounded_read(args.report,2_000_000)
            saved = Package.model_validate_json(raw)
            item = evaluate(issue,saved.body.settings)
            if raw != canonical(item.model_dump(mode="json")).encode():
                raise ValueError("Report bytes differ from synthetic replay")
    except (OSError,ValueError) as exc:
        parser.error(f"Scenario risk refused: {exc}")
    print(json.dumps(dict(id=item.id,classification=item.body.classification,execution=item.body.execution,
                          signal=item.body.signal,candidates=len(item.body.candidates),
                          modeled_horizons=sum(h.summary is not None for c in item.body.candidates for h in c.horizons))))


if __name__=="__main__":
    main()
