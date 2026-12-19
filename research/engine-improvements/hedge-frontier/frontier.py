"""Paired synthetic dealer-book hedge frontier; not an execution protocol."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from math import exp, floor, ceil, sqrt, trunc, copysign
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[2] / 'apps' / 'engine'
sys.path.insert(0, str(ENGINE))
from evidence.storage import canonical, digest
from qresearch.option_account import Account
from qresearch.options import values


PATHS = 128
EVENTS = 156
SEED = 917_405
BOOTSTRAPS = 2_000
TAIL = .05
BANDS = (0, 15, 40, 90, 180, None)  # post-trade residual target when triggered, in shares
SPOT = STRIKE = 100.
VOLATILITY = .22
RATE = .02
MATURITY = 30 / 252
DT = 1 / (252 * 78)
MULTIPLIER = 100
CASH = 100_000.
OPTION_FEE = .02
STOCK_FEE_BPS = .5
STOCK_SLIP_BPS = 1.
OPTION_TICK = .01


@dataclass(frozen=True)
class Scenario:
    name: str
    vol_multiplier: float = 1.
    stock_cost_multiplier: float = 1.
    jump: float = 0.


SCENARIOS = (
    Scenario('matched'),
    Scenario('triple_stock_friction', stock_cost_multiplier=3.),
    Scenario('volatility_and_jump', vol_multiplier=1.6, jump=.045),
)


def _indices(size, batch):
    return np.random.default_rng(3945).integers(0, size, size=(batch, size))


def _account():
    return Account(CASH, MULTIPLIER, STRIKE, 'call', 5)


def common_inputs(paths, events):
    """Predraw spot shocks, jump signs, and option quantity independently of hedge choice."""
    rng = np.random.default_rng(SEED)
    shocks = rng.standard_normal((paths, events))
    signs = rng.choice([-1., 1.], size=paths)
    flow = np.zeros((paths, events + 1), dtype=int)
    # Fixed synthetic option flow: opening short, two additional sold blocks, two buys.
    # All quantities are set ex ante and no quote/arrival model is optimized.
    flow[:, 0] = -1
    for location, side in [(events//5, -1), (2*events//5, 1), (3*events//5, -1), (4*events//5, 1)]:
        flow[:, location] = side * rng.integers(1, 3, size=paths)
    return shocks, signs, flow


def scenario_paths(shocks, signs, scenario):
    sigma = VOLATILITY * scenario.vol_multiplier
    changes = (RATE - .5 * sigma**2) * DT + sigma * sqrt(DT) * shocks
    changes[:, (changes.shape[1] - 1)//2] += scenario.jump * signs
    return SPOT * np.exp(np.pad(np.cumsum(changes, axis=1), ((0, 0), (1, 0))))


def marks(spots):
    models = [values(float(s), STRIKE, MATURITY-i*DT, RATE, VOLATILITY, 'call') for i,s in enumerate(spots)]
    return [(m['price'],m['delta']) for m in models]


def stock_terms(spot, quantity, scenario):
    """Adverse fill price and basis-point fee, consistently including terminal close."""
    factor = scenario.stock_cost_multiplier / 10_000
    price = spot * (1 + copysign(STOCK_SLIP_BPS * factor, quantity))
    fee = abs(quantity) * price * STOCK_FEE_BPS * factor
    slip = abs(quantity) * abs(price - spot)
    return price, fee, slip


def hedge_target(account, delta, band):
    """Observed delta outside band issues a target for the following event."""
    if band is None:
        return None
    option_delta = account.contracts * account.multiplier * delta
    imbalance = account.shares + option_delta
    if abs(imbalance) <= band:
        return None
    # Conservative whole-share rounding; do not round farther in the intended trade direction.
    target = account.shares + trunc(copysign(band, imbalance) - imbalance)
    return target if target != account.shares else None


def _terminal_close(account, spot, fair, scenario):
    # Like the earlier frozen dealer study: an assumed full-position external close.
    half = max(.03, .0025*fair)
    bid = max(0., floor((fair-half)/OPTION_TICK)*OPTION_TICK)
    ask = ceil((fair+half)/OPTION_TICK)*OPTION_TICK
    option_cash = account.contracts * account.multiplier * (bid if account.contracts > 0 else ask)
    option_fee = abs(account.contracts)*OPTION_FEE
    stock_cash, fee, slip = 0., 0., 0.
    if account.shares:
        price, fee, slip = stock_terms(spot, -account.shares, scenario)
        stock_cash = account.shares * price
    closed = account.cash + option_cash + stock_cash - option_fee - fee
    marked = account.cash + account.contracts*account.multiplier*fair + account.shares*spot
    if closed > marked + 1e-8:
        raise RuntimeError('Modeled liquidation cannot add marked value')
    return closed, fee, slip, option_fee, abs(option_cash - account.contracts*account.multiplier*fair)


def replay(spots, model, flow, scenario, band, *, audit=False):
    account = _account()
    delta_squares, stock_cost, option_cost, stock_units = [], 0., 0., 0
    previous_target = None
    actions = []
    stock_rejects = breach_events = 0
    for i, (s, (fair, delta), q) in enumerate(zip(spots, model, flow, strict=True)):
        spot, q = float(s), int(q)
        if previous_target is not None:
            change = previous_target - account.shares
            if change:
                value, fee, slip = stock_terms(spot, change, scenario)
                accepted = account.transact('stock', change, value, fee, spot)['accepted']
                if audit:
                    actions.append((i-1,i,'stock',change,accepted))
                if accepted:
                    stock_cost += fee + slip
                    stock_units += abs(change)
                else:
                    stock_rejects += 1
        if q:
            # Marks are shared; fixed hypothetical flow crosses at model fair, not observed quotes.
            # Account must keep the common accepted book invariant, or no paired result is valid.
            fee = abs(q)*OPTION_FEE
            if fair <= 0 or not account.transact('option', q, fair, fee, spot)['accepted']:
                raise ValueError('Precommitted option flow rejected; paired book would differ')
            option_cost += fee
            if audit:
                actions.append((i,i,'option',q,True))
        delta_squares.append((account.shares + account.contracts*account.multiplier*delta)**2)
        breach_events += account.cash < account.reserve(spot)
        previous_target = hedge_target(account, delta, band)
    terminal, fee, slip, option_fee, option_cross = _terminal_close(account, spot, fair, scenario)
    if audit and account.shares:
        actions.append((i,i,'terminal-modeled-liquidation',-account.shares,True))
    return dict(
        terminal_pnl=terminal-CASH, stock_cost=stock_cost+fee+slip,
        option_cost=option_cost+option_fee+option_cross, stock_units=stock_units+abs(account.shares),
        delta_rmse=sqrt(sum(delta_squares)/len(delta_squares)),
        terminal_default=terminal<0, stock_rejections=stock_rejects,
        reserve_breach_events=breach_events, trace=actions,
    )


def expected_shortfall(losses, alpha=TAIL):
    """Worst alpha empirical probability mass, with fractional weight at the final order statistic."""
    xs = np.sort(np.asarray(losses), axis=-1)[...,::-1]
    size = xs.shape[-1]
    if not size or not 0 < alpha <= 1:
        raise ValueError('Nonempty loss observations and valid tail mass required')
    mass = size*alpha
    whole = int(mass)
    partial = (mass-whole)*xs[...,whole] if whole < size else 0.
    return (xs[...,:whole].sum(axis=-1)+partial)/mass


def _sample_stats(rows, draws):
    pnl = np.asarray([x['terminal_pnl'] for x in rows])
    fee = np.asarray([x['stock_cost'] for x in rows])
    values_ = {'terminal_std': float(pnl.std(ddof=1)),
               'terminal_es95_loss': float(expected_shortfall(-pnl)),
               'mean_stock_friction': float(fee.mean())}
    resampled = {'terminal_std': pnl[draws].std(axis=1, ddof=1),
                 'terminal_es95_loss': expected_shortfall(-pnl[draws]),
                 'mean_stock_friction': fee[draws].mean(axis=1)}
    return values_, resampled


def _dominants(rows, item):
    keys = ('terminal_std','terminal_es95_loss','mean_stock_friction')
    other = lambda a,key:a['metrics'][key]
    return [x['policy'] for x in rows if x is not item
            and all(other(x,k) <= other(item,k) + 1e-9 for k in keys)
            and any(other(x,k) < other(item,k) - 1e-9 for k in keys)]


def study(paths=PATHS, events=EVENTS, bootstraps=BOOTSTRAPS):
    if not 16 <= paths <= 512 or not 20 <= events <= 390 or not 100 <= bootstraps <= 5_000:
        raise ValueError('Out-of-bounds study budget')
    shocks, signs, flow = common_inputs(paths, events)
    draws = _indices(paths, bootstraps)   # every policy and metric uses the same path bootstrap indices
    studies = []
    for scenario in SCENARIOS:
        spots = scenario_paths(shocks, signs, scenario)
        model = [marks(path) for path in spots]
        rows, baseline = [], None
        for band in BANDS:
            obs = [replay(spot,m,f,scenario,band) for spot,m,f in zip(spots,model,flow, strict=True)]
            stats, replicas = _sample_stats(obs, draws)
            if baseline is None:
                baseline = stats, replicas
            paired = {k: dict(difference=stats[k]-baseline[0][k],
                              interval95=np.quantile(replicas[k]-baseline[1][k],[.025,.975]).tolist())
                      for k in stats}
            means = {k: float(np.mean([r[k] for r in obs]))
                     for k in ('option_cost','stock_units','delta_rmse','terminal_pnl')}
            counts = {k:sum(r[k] for r in obs) for k in ('terminal_default','stock_rejections','reserve_breach_events')}
            rows.append(dict(policy='unhedged' if band is None else f'band_{band}', band_shares=band,
                             metrics=stats | means | counts, paired_vs_band_0=paired))
        for row in rows:
            row['dominated_by'] = _dominants(rows,row)
            row['point_frontier'] = not row['dominated_by']
        studies.append(dict(scenario=scenario.name,
                            common_spot_tape_sha256=digest(spots.tolist()), arms=rows))
    return dict(protocol='synthetic-hedge-band-frontier-v1', paths=paths, events=events,
                bootstrap_replications=bootstraps, seed=SEED, option_tape_sha256=digest(flow.tolist()),
                source_sha256={p.name:digest(p.read_bytes()) for p in (
                    Path(__file__),ENGINE/'qresearch/options.py',ENGINE/'qresearch/option_account.py')},
                python=sys.version.split()[0], numpy=np.__version__, scenarios=studies,
                pricing_volatility=VOLATILITY, executions_authorized=False, market_validation=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--paths',type=int,default=PATHS)
    parser.add_argument('--events',type=int,default=EVENTS)
    parser.add_argument('--bootstraps',type=int,default=BOOTSTRAPS)
    a = parser.parse_args()
    result = study(a.paths,a.events,a.bootstraps)
    print(canonical(dict(id=digest(result), result=result)))


if __name__ == '__main__':
    main()
