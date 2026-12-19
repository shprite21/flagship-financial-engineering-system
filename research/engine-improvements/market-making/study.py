"""Costed synthetic market-making experiment. No feed, broker, or activation."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
from json import dumps, loads
from math import ceil, exp, floor, sqrt, tanh, trunc
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[2] / "apps" / "engine"
sys.path.insert(0, str(ENGINE))
from qresearch.option_account import Account
from qresearch.option_simulation import SimulationConfig, simulate
from qresearch.options import values

DEVELOPMENT = tuple(range(10_000, 10_024))
VALIDATION = (("A", tuple(range(210_000, 210_048))), ("B", tuple(range(870_000, 870_048))))
CI_REPS = 5000
MAX_MEAN_RMSE = 220.0
MAX_P95_PATH_RMSE = 300.0
MIN_MEAN_TURNOVER = 100.0
MIN_EACH_TURNOVER = 20
MAX_TAIL_LOSS = 3000.0  # mean of worst ceil(5%) cash P&Ls
STUDY = "costed-making-v1"


@dataclass(frozen=True)
class Policy:
    id: str
    move_width: float
    hedge_trigger: int
    residual_target: int
    size: int


POLICIES = (
    Policy("band-60-width-1", 1.0, 60, 25, 3),
    Policy("band-90-width-1", 1.0, 90, 40, 3),
    Policy("band-60-width-1.5", 1.5, 60, 25, 3),
    Policy("band-90-width-1.5", 1.5, 90, 40, 3),
)


@dataclass(frozen=True)
class Scenario:
    id: str
    realized_vol_mult: float = 1.
    hedge_cost_mult: float = 1.
    willingness_mult: float = 1.
    selection_strength: float = .25
    jump: float = 0.


SCENARIOS = (
    Scenario("matched"),
    Scenario("wide-underlying-cost", hedge_cost_mult=3.),
    Scenario("thin-customer-budget", willingness_mult=.50),
    Scenario("toxic-fast", realized_vol_mult=1.6, willingness_mult=.70,
             selection_strength=1., jump=.045),
)
OPTIMISTIC = Scenario("optimistic", realized_vol_mult=.8, hedge_cost_mult=.5,
                      willingness_mult=1.5, selection_strength=.10)


@dataclass(frozen=True)
class Quote:
    bid: float
    ask: float
    bid_size: int
    ask_size: int
    step: int

    @property
    def mid(self):
        return (self.bid + self.ask) / 2


def stock_terms(cfg, scenario, spot, qty):
    price = spot * (1 + (1 if qty > 0 else -1) *
                    cfg.hedge_slippage_bps * scenario.hedge_cost_mult / 10_000)
    return price, abs(qty) * price * cfg.hedge_cost_bps * scenario.hedge_cost_mult / 10_000


def quotes(cfg, a, spot, fair, delta, dt, step, policy):
    ratio = a.contracts / cfg.max_contracts
    width = max(cfg.min_spread, fair * cfg.spread_bps / 10_000 + abs(ratio) * .10 * max(fair, 1))
    mid = max(cfg.tick_size, fair - cfg.inventory_skew * ratio * max(fair, 1))
    size_buy = size_sell = 25
    if policy is not None:
        expected_move = abs(delta) * spot * cfg.volatility * sqrt(dt)
        expected_hedge_cost = abs(delta) * spot * (cfg.hedge_cost_bps + cfg.hedge_slippage_bps) / 10_000
        per_unit_cost = cfg.option_fee_per_contract / cfg.multiplier + expected_hedge_cost
        half = max(width / 2, policy.move_width * expected_move + per_unit_cost)
        # Same inventory-lean sign as baseline, but cap lean to avoid quoting
        # away the entire compensation buffer to unwind inventory.
        lean = (fair - mid)
        mid = max(cfg.tick_size, fair - min(half * .45, max(-half * .45, lean)))
        width = 2 * half
        risk = a.shares + a.contracts * cfg.multiplier * delta
        unit = cfg.multiplier * delta

        def capacity(sign):
            # Size based on the information available when posting, not a
            # guarantee after the next move; de-risking quotes remain possible.
            return max((n for n in range(1, policy.size + 1)
                        if abs(a.contracts + sign * n) <= cfg.max_contracts
                        and abs(risk + sign * n * unit) <= max(180., abs(risk))), default=0)
        size_buy, size_sell = capacity(1), capacity(-1)
    tick = cfg.tick_size
    bid = floor(max(tick, mid - width / 2) / tick) * tick
    ask = ceil(max(bid + tick, mid + width / 2) / tick) * tick
    return Quote(bid, ask, size_buy, size_sell, step)


def hedge_target(cfg, a, delta, policy, hedged):
    if not hedged:
        return None
    net = a.shares + a.contracts * cfg.multiplier * delta
    trigger = policy.hedge_trigger if policy else cfg.hedge_threshold_shares
    if abs(net) <= trigger:
        return None
    remaining = ((1 if net > 0 else -1) * policy.residual_target) if policy else 0
    return trunc(remaining - a.contracts * cfg.multiplier * delta)


def customer_fill(q, fair, direction, arrivals, draw, qsize, willingness, cfg, scenario):
    """Common shocks; reservation value is finite and executes only at a posted quote."""
    if arrivals > cfg.arrival_probability:
        return 0, 0.
    relative_mark = (fair - q.mid) / max(fair, 1e-8)
    p_buy = .5 + .35 * tanh(7.5 * relative_mark + scenario.selection_strength * direction)
    buy = draw < p_buy
    # Independent per-event reservation offset. Less eager flow skips costly
    # quotes; informed flow still crosses when the old quote has become cheap.
    budget = (.02 + .14 * willingness) * scenario.willingness_mult
    if buy and q.ask <= fair + budget:
        return -min(q.ask_size, qsize), q.ask
    if not buy and q.bid >= max(0, fair - budget):
        return min(q.bid_size, qsize), q.bid
    return 0, 0.


def terminal_cash(cfg, scenario, a, spot, fair):
    """Separate conservative research exit (not a filled exchange or expiry order)."""
    # Use the same explicit modeled costs for every arm. No liquidity premise
    # enters ordinary fills. The assumed full terminal liquidation is disclosed.
    option_half = max(.03, fair * .0025)
    bid = max(0., floor((fair - option_half) / cfg.tick_size) * cfg.tick_size)
    ask = ceil((fair + option_half) / cfg.tick_size) * cfg.tick_size
    amount = a.contracts * cfg.multiplier * (bid if a.contracts > 0 else ask)
    fees = abs(a.contracts) * cfg.option_fee_per_contract
    stock_amount = 0.
    if a.shares:
        price, fee = stock_terms(cfg, scenario, spot, -a.shares)
        stock_amount = a.shares * price
        fees += fee
    marked = a.cash + a.contracts * cfg.multiplier * fair + a.shares * spot
    cash = a.cash + amount + stock_amount - fees
    if cash > marked + 1e-7:
        raise RuntimeError("Liquidation created value versus marking")
    return cash, marked, fees


def replay(seed, scenario, policy=None, *, hedged=True, spot_path=None, audit=False, cfg=None):
    """Strategy decisions take only observed state; today consumes yesterday's instructions."""
    cfg = cfg or SimulationConfig(seed=seed)
    dt = 1 / (252 * cfg.steps_per_day)
    a = Account(cfg.initial_cash, cfg.multiplier, cfg.strike, cfg.option_type, cfg.max_contracts)
    rng = np.random.default_rng(seed)
    shocks = rng.standard_normal(cfg.steps)
    flow = np.random.default_rng(seed ^ 0x5A5A5A5A)
    # Draw every event before any branch so abstention cannot resequence demand.
    draws = flow.random((3, cfg.steps))
    qtys = np.minimum(25, flow.poisson(cfg.mean_quantity, cfg.steps) + 1)
    path = [cfg.spot]
    actual_vol = cfg.volatility * scenario.realized_vol_mult
    for i, z in enumerate(shocks):
        jump = (scenario.jump if seed % 2 else -scenario.jump) if i == cfg.steps // 2 else 0.
        path.append(path[-1] * exp((cfg.drift - .5 * actual_vol ** 2) * dt
                                  + actual_vol * sqrt(dt) * float(z) + jump))
    if spot_path is not None:
        path = list(spot_path)
        if len(path) != cfg.steps + 1 or path[0] != cfg.spot or not (
                np.isfinite(path).all() and np.all(np.asarray(path) > 0)):
            raise ValueError("Invalid test price path")
    deltas, trace = [], []
    opt_vol = hedge_vol = collateral_breach = rejected = 0
    fees_option = fees_stock = slippage = spread_capture = 0.
    stock_target, q = None, None
    for i, spot in enumerate(path):
        v = values(spot, cfg.strike, cfg.maturity_years - i * dt, cfg.rate, cfg.volatility, cfg.option_type)
        fair, delta = v["price"], v["delta"]
        if stock_target is not None and stock_target != a.shares:
            qty = stock_target - a.shares
            price, fee = stock_terms(cfg, scenario, spot, qty)
            done = a.transact("stock", qty, price, fee, spot)["accepted"]
            if audit:
                trace.append((i, i - 1, "stock", qty, price, done))
            if done:
                hedge_vol += abs(qty)
                fees_stock += fee
                slippage += abs(qty) * abs(price - spot)
            else:
                rejected += 1
        if q is not None:
            direction = int(spot > path[i - 1]) - int(spot < path[i - 1])
            qty, price = customer_fill(q, fair, direction, float(draws[0, i-1]), float(draws[1, i-1]),
                                       int(qtys[i-1]), float(draws[2, i-1]), cfg, scenario)
            if qty:
                fee = abs(qty) * cfg.option_fee_per_contract
                done = a.transact("option", qty, price, fee, spot)["accepted"]
                if audit:
                    trace.append((i, q.step, "option", qty, price, done))
                if done:
                    opt_vol += abs(qty)
                    fees_option += fee
                    spread_capture += qty * cfg.multiplier * (fair - price)
                else:
                    rejected += 1
        if i:
            deltas.append(a.shares + a.contracts * cfg.multiplier * delta)
            collateral_breach += int(a.cash < a.reserve(spot))
        if i != cfg.steps:
            q = quotes(cfg, a, spot, fair, delta, dt, i, policy)
            stock_target = hedge_target(cfg, a, delta, policy, hedged)
    close, marked, exit_fees = terminal_cash(cfg, scenario, a, spot, fair)
    result = dict(cash_pnl=close - cfg.initial_cash, marked_pnl=marked - cfg.initial_cash,
                  closeout_cost=marked - close, terminal_fees=exit_fees,
                  residual_rmse=float(np.sqrt(np.mean(np.square(deltas)))),
                  max_absolute_delta=max(map(abs, deltas)), option_volume=opt_vol,
                  hedge_volume=hedge_vol, option_fees=fees_option, hedge_fees=fees_stock,
                  hedge_slippage=slippage, immediate_option_markout=spread_capture,
                  collateral_breach_events=collateral_breach, rejected_orders=rejected,
                  final_default=close < 0., contracts_before_close=a.contracts, shares_before_close=a.shares)
    if audit:
        result["trace"] = trace
    return result


def encode(obj):
    return dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def sources():
    files = [Path(__file__), ENGINE / "qresearch/option_account.py",
             ENGINE / "qresearch/option_simulation.py", ENGINE / "qresearch/options.py",
             ENGINE / "qresearch/origins/options/order_flow.py"]
    return {str(p.relative_to(ENGINE.parents[1])): sha256(p.read_bytes()).hexdigest() for p in files}


def limits():
    return dict(max_mean_rmse=MAX_MEAN_RMSE, max_p95_path_rmse=MAX_P95_PATH_RMSE,
                min_mean_option_contracts=MIN_MEAN_TURNOVER, min_each_option_contracts=MIN_EACH_TURNOVER,
                max_worst_5pct_mean_loss=MAX_TAIL_LOSS, max_defaults=0)


def ci(x, seed=93913):
    x = np.asarray(x, dtype=float)
    selected = np.random.default_rng(seed).integers(0, len(x), size=(CI_REPS, len(x)))
    return np.quantile(x[selected].mean(axis=1), [.025, .975]).tolist()


def aggregates(rows):
    xs = np.array([r["cash_pnl"] for r in rows])
    rmses = [r["residual_rmse"] for r in rows]
    volumes = [r["option_volume"] for r in rows]
    tail = -np.sort(xs)[:ceil(.05 * len(xs))].mean()
    return dict(paths=len(rows), mean_cash_pnl=float(xs.mean()), mean_cash_pnl_ci95=ci(xs),
                positive_cash_paths=int(np.count_nonzero(xs > 0)), mean_delta_rmse=float(np.mean(rmses)),
                p95_path_delta_rmse=float(np.quantile(rmses, .95)),
                max_absolute_delta=float(max(r["max_absolute_delta"] for r in rows)),
                min_contracts=int(min(volumes)), mean_contracts=float(np.mean(volumes)),
                worst_5pct_mean_loss=float(tail), worst_path_cash_pnl=float(xs.min()),
                defaults=sum(r["final_default"] for r in rows),
                mean_marked_pnl=float(np.mean([r["marked_pnl"] for r in rows])),
                mean_closeout_cost=float(np.mean([r["closeout_cost"] for r in rows])),
                mean_option_fees=float(np.mean([r["option_fees"] for r in rows])),
                mean_hedge_fees=float(np.mean([r["hedge_fees"] for r in rows])),
                mean_hedge_slippage=float(np.mean([r["hedge_slippage"] for r in rows])),
                mean_immediate_option_markout=float(np.mean([r["immediate_option_markout"] for r in rows])),
                mean_collateral_breach_events=float(np.mean([r["collateral_breach_events"] for r in rows])))


def risk_pass(x):
    return (x["mean_delta_rmse"] <= MAX_MEAN_RMSE and x["p95_path_delta_rmse"] <= MAX_P95_PATH_RMSE
            and x["defaults"] == 0 and x["worst_5pct_mean_loss"] <= MAX_TAIL_LOSS)


def active(x):
    return x["mean_contracts"] >= MIN_MEAN_TURNOVER and x["min_contracts"] >= MIN_EACH_TURNOVER


def develop():
    results = {p.id: aggregates([replay(seed, SCENARIOS[0], p) for seed in DEVELOPMENT]) for p in POLICIES}
    eligible = [p for p in POLICIES if risk_pass(results[p.id]) and active(results[p.id])]
    # If no candidate meets safety/activity, still display a diagnostic freeze
    # for the least-risk candidate, but the final gates cannot pass.
    pick = (max(eligible, key=lambda p: results[p.id]["mean_cash_pnl"]) if eligible else
            min(POLICIES, key=lambda p: results[p.id]["mean_delta_rmse"]))
    body = dict(study=STUDY, decision="eligible" if eligible else "diagnostic_only",
                development_seeds=DEVELOPMENT, variants=results, policy=asdict(pick), limits=limits(),
                validation_seed_families=VALIDATION, sources=sources(),
                numpy=np.__version__, python=sys.version.split()[0])
    return dict(body=body, digest=sha256(encode(body)).hexdigest())


def validated_policy(freeze):
    body = freeze["body"]
    if sha256(encode(body)).hexdigest() != freeze["digest"]:
        raise ValueError("Freeze digest mismatch")
    if (body["study"] != STUDY or body["sources"] != sources()
            or body["limits"] != limits() or encode(body["development_seeds"]) != encode(DEVELOPMENT)
            or encode(body["validation_seed_families"]) != encode(VALIDATION)
            or body["numpy"] != np.__version__ or body["python"] != sys.version.split()[0]):
        raise ValueError("Study, source, environment, or preregistered gates differ")
    p = Policy(**body["policy"])
    if p not in POLICIES:
        raise ValueError("Policy was not in the development grid")
    return p


def comparison(scenario, seeds, policy):
    arms = {label: [replay(seed, scenario, p, hedged=hedged) for seed in seeds]
            for label, p, hedged in (("fixed_unhedged", None, False), ("fixed_hedged", None, True),
                                     ("candidate", policy, True))}
    result = {label: aggregates(rows) for label, rows in arms.items()}
    for label in ("fixed_unhedged", "fixed_hedged"):
        pnl = [a["cash_pnl"] - b["cash_pnl"] for a, b in zip(arms["candidate"], arms[label], strict=True)]
        result["paired_cash_vs_" + label] = dict(mean=float(np.mean(pnl)), ci95=ci(pnl))
    result["candidate_risk_pass"] = risk_pass(result["candidate"])
    result["candidate_activity_pass"] = active(result["candidate"])
    result["candidate_cash_evidence"] = (result["candidate"]["mean_cash_pnl_ci95"][0] > 0 and
        all(result["paired_cash_vs_" + label]["ci95"][0] > 0 for label in ("fixed_unhedged", "fixed_hedged")))
    return result


def validate(freeze):
    p = validated_policy(freeze)
    if set(DEVELOPMENT) & set(seed for _, seeds in VALIDATION for seed in seeds):
        raise RuntimeError("Development and validation overlap")
    matched = {label: comparison(SCENARIOS[0], seeds, p) for label, seeds in VALIDATION}
    seeds = tuple(seed for _, family in VALIDATION for seed in family)
    adverse = {scenario.id: comparison(scenario, seeds, p) for scenario in SCENARIOS[1:]}
    matched_pass = freeze["body"]["decision"] == "eligible" and all(
        r["candidate_risk_pass"] and r["candidate_activity_pass"] and r["candidate_cash_evidence"]
        for r in matched.values())
    stress_pass = all(r["candidate_risk_pass"] and r["candidate_activity_pass"] and r["candidate_cash_evidence"]
                      for r in adverse.values())
    return dict(study=STUDY, synthetic=True, execution="disabled", freeze_sha256=freeze["digest"],
                policy=asdict(p), assumptions=[asdict(s) for s in (*SCENARIOS, OPTIMISTIC)],
                fixed_cfg=SimulationConfig(seed=0).model_dump(), matched_families=matched,
                adverse=adverse, optimistic_not_a_gate=comparison(OPTIMISTIC, seeds, p),
                matched_pass=matched_pass, adverse_pass=stress_pass,
                disposition="synthetic_pass" if matched_pass and stress_pass else "not_validated")


def legacy():
    output = {}
    for label, threshold in (("unhedged", 100000.), ("delta_hedged", 15.)):
        metrics = [simulate(SimulationConfig(seed=i, hedge_threshold_shares=threshold))
                   ["results"]["Options simulation"]["metrics"] for i in range(64)]
        output[label] = {key: float(np.mean([m[key] for m in metrics])) for key in
                         ("net_pnl", "delta_rmse_shares", "hedge_fees", "hedge_slippage")}
    return dict(seed_first=0, seed_last=63, terminal="marked_not_closed", legacy=output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("legacy", "develop", "validate"))
    parser.add_argument("--freeze", type=Path)
    args = parser.parse_args()
    if args.stage == "validate" and args.freeze is None:
        parser.error("validate requires --freeze from the development run")
    if args.stage != "validate" and args.freeze is not None:
        parser.error("--freeze is only for validate")
    result = (legacy() if args.stage == "legacy" else develop() if args.stage == "develop"
              else validate(loads(args.freeze.read_text(encoding="utf-8"))))
    print(dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
