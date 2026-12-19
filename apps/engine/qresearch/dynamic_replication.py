"""One-period replication and a matched-path discrete delta-hedging experiment."""
from math import exp, sqrt
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.special import ndtr

from .options import values


HEDGE_STEPS = (1, 4, 16, 64)
LAB_VERSION = 'dynamic-replication-v1'


class DynamicReplicationConfig(BaseModel):
    """Bounded non-dividend-paying European claim and synthetic path settings."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, validate_default=True)
    spot: float = Field(100, ge=.01, le=10_000)
    strike: float = Field(100, ge=.01, le=10_000)
    maturity_years: float = Field(1, ge=1 / 252, le=1)
    rate: float = Field(.05, ge=-.10, le=.15)
    model_volatility: float = Field(.2, ge=.01, le=1)
    realized_volatility: float = Field(.2, ge=0, le=1)
    hedge_cost_bps: float = Field(10, ge=0, le=100)
    option_type: Literal['call', 'put'] = 'call'
    paths: int = Field(4096, ge=256, le=16_384, strict=True)
    seed: int = Field(1729, ge=0, le=2**32 - 1, strict=True)


def one_period(c: DynamicReplicationConfig):
    """Solve the two cash-flow equations and check against independent state weights."""
    down, up = .8 * c.spot, 1.2 * c.spot
    growth = exp(c.rate * c.maturity_years)
    if not down < c.spot * growth < up:
        raise ValueError('One-period experiment would admit arbitrage')
    sign = 1 if c.option_type == 'call' else -1
    down_payoff, up_payoff = (max(sign * (s - c.strike), 0.) for s in (down, up))
    delta = (up_payoff - down_payoff) / (up - down)
    cash = (down_payoff - delta * down) / growth
    p_up = (c.spot * growth - down) / (up - down)
    price = delta * c.spot + cash
    state_price = ((1 - p_up) * down_payoff + p_up * up_payoff) / growth
    return dict(
        spot=c.spot, strike=c.strike, funding_growth=growth, down_spot=down, up_spot=up,
        down_payoff=down_payoff, up_payoff=up_payoff, delta=delta, cash=cash, price=price,
        up_risk_neutral_weight=p_up, independent_state_price=state_price,
        price_residual=price - state_price,
        down_residual=delta * down + cash * growth - down_payoff,
        up_residual=delta * up + cash * growth - up_payoff,
    )


def _hedge_delta(c, spot, remaining):
    """Vectorized BSM delta on live hedge nodes only, never the expiry kink."""
    sigma = c.model_volatility
    d1 = (np.log(spot / c.strike) + (c.rate + .5 * sigma**2) * remaining) / (
        sigma * sqrt(remaining)
    )
    return ndtr(d1) if c.option_type == 'call' else -ndtr(-d1)


def _mean_stats(data):
    center = float(np.mean(data))
    se = float(np.std(data, ddof=1) / sqrt(len(data)))
    return center, se, [center - 1.96 * se, center + 1.96 * se]


def _metrics(steps, frictionless, drag, turnover):
    errors = frictionless - drag
    mean, se, interval = _mean_stats(errors)
    return dict(
        hedges_before_expiry=steps, mean_error=mean, mean_error_se=se,
        mean_error_ci95=interval, error_rmse=float(np.sqrt(np.mean(errors**2))),
        no_cost_rmse=float(np.sqrt(np.mean(frictionless**2))),
        error_p05=float(np.quantile(errors, .05, method='linear')),
        error_p95=float(np.quantile(errors, .95, method='linear')),
        mean_drag_at_expiry=float(np.mean(drag)), mean_turnover=float(np.mean(turnover)),
    )


def _hedge(c, prices, steps, premium, payoff, cancel):
    """Model a short premium and a self-financing stock hedge per underlying unit."""
    maturity = c.maturity_years
    dt = maturity / steps
    growth = exp(c.rate * dt)
    costs = c.hedge_cost_bps / 10_000
    cash, drag, turnover, delta = (np.zeros(c.paths) for _ in range(4))
    cash.fill(premium)
    for i in range(steps):
        if cancel():
            raise InterruptedError()
        if i:
            cash *= growth
            drag *= growth
        stock_price = prices[:, i * (HEDGE_STEPS[-1] // steps)]
        target = _hedge_delta(c, stock_price, maturity * (steps - i) / steps)
        size = target - delta
        notional = abs(size) * stock_price
        cash -= size * stock_price
        drag += notional * costs
        turnover += notional
        delta = target
    liquidation = abs(delta) * prices[:, -1]
    turnover += liquidation
    drag = drag * growth + liquidation * costs
    frictionless = cash * growth + delta * prices[:, -1] - payoff
    return _metrics(steps, frictionless, drag, turnover), frictionless, drag


def dynamic_replication(c: DynamicReplicationConfig, cancel=lambda: False, progress=lambda *_: None):
    if cancel():
        raise InterruptedError()
    one = one_period(c)
    model = values(c.spot, c.strike, c.maturity_years, c.rate, c.model_volatility, c.option_type)
    realized_reference = values(
        c.spot, c.strike, c.maturity_years, c.rate, c.realized_volatility, c.option_type
    )['price']
    rng = np.random.Generator(np.random.PCG64(c.seed))
    h = c.maturity_years / HEDGE_STEPS[-1]
    normals = rng.standard_normal((c.paths, HEDGE_STEPS[-1]))
    sigma = c.realized_volatility
    log_increments = (c.rate - .5 * sigma**2) * h + sigma * sqrt(h) * normals
    prices = np.empty((c.paths, HEDGE_STEPS[-1] + 1))
    prices[:, 0] = c.spot
    prices[:, 1:] = c.spot * np.exp(np.cumsum(log_increments, axis=1))
    sign = 1 if c.option_type == 'call' else -1
    payoff = np.maximum(sign * (prices[:, -1] - c.strike), 0.)
    mean, se, interval = _mean_stats(exp(-c.rate * c.maturity_years) * payoff)
    cadence, baseline = [], None
    for i, steps in enumerate(HEDGE_STEPS):
        row, gross, drag = _hedge(c, prices, steps, model['price'], payoff, cancel)
        after = gross - drag
        if baseline is None:
            baseline = after
        paired_mean, paired_se, paired_interval = _mean_stats(after - baseline)
        row.update(paired_mean_vs_one=paired_mean, paired_se_vs_one=paired_se,
                   paired_mean_ci95_vs_one=paired_interval)
        cadence.append(row)
        progress(i + 1, len(HEDGE_STEPS))

    exercise = one_period(DynamicReplicationConfig(strike=105, hedge_cost_bps=0))
    return dict(
        name='From payoff replication to discrete delta hedging', synthetic=True,
        lesson_version=LAB_VERSION, execution_authorized=False, market_validation=False,
        rng=dict(algorithm='NumPy Generator PCG64', seed=c.seed, common_fine_grid=HEDGE_STEPS[-1]),
        results={
            'One-period replication': {'metrics': one},
            'Discrete hedge': {
                'metrics': dict(
                    opening_model_premium=model['price'], opening_delta=model['delta'],
                    analytic_price_at_realized_vol=realized_reference,
                    terminal_payoff_pv=mean, terminal_payoff_pv_se=se,
                    terminal_payoff_pv_ci95=interval, paths=c.paths,
                ),
                'cadence': cadence,
            },
            'Worked exercise': {'metrics': exercise},
        },
        charts=[dict(section='Discrete hedge', table='cadence', x='hedges_before_expiry',
                     keys=['error_rmse', 'no_cost_rmse'], label='Short-hedge terminal error RMSE')],
        limitations=[
            'Synthetic, exact risk-neutral GBM on one shared time grid. No market observations, '
            'dividends, jumps, financing spread, or broker connectivity.',
            'Short one option. Start with its theoretical premium, rebalance fractional underlying '
            'shares at the model spot, liquidate at expiry, then pay the option payoff. Friction '
            'is proportional to every hedge trade including opening and liquidation, with no '
            'option costs or executable quote/size evidence.',
            'Error = terminal hedged position after costs and option settlement. Matched paths '
            'make comparisons paired. Displayed intervals are normal-approximation Monte Carlo '
            'intervals for a mean under the stated model, not market confidence or tail intervals.',
            'The one-period tree fixes branches at 0.8× and 1.2× spot independently of GBM '
            'volatility; its exact tree price is not a BSM pricing estimate.',
        ],
    )
