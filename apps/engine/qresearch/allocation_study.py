"""Retrospective comparison of long-only allocation rules on identical executions."""
from __future__ import annotations

import numpy as np
from pydantic import Field
from scipy.optimize import linprog, minimize
from scipy.special import expit
from scipy.sparse import eye, hstack

from .equity_account import ACCOUNT_LIMITATIONS, AccountConfig, simulate_account


class AllocationConfig(AccountConfig):
    history_id: str = ""
    training_returns: int = Field(252, ge=80, le=504)
    refit_every: int = Field(21, ge=10, le=126)
    tail_budget: float = Field(.02, gt=0, le=.2)
    risky_fraction: float = Field(.9, gt=0, le=.98)
    risk_aversion: float = Field(8, gt=0, le=100)


def conditional_mass(returns):
    """One-sided two-state filter with fixed transitions and formation-window scale."""
    market = returns.mean(axis=1)
    scale = max(market.std(ddof=1), 1e-8)
    quiet, stress = .65 * scale, 1.8 * scale
    probability = .03 / (.03 + .12)
    posteriors = []
    for observation in market:
        prior = .03 + .85 * probability
        log_odds = np.log(prior / (1 - prior)) + np.log(quiet / stress)
        log_odds += .5 * observation**2 * (1 / quiet**2 - 1 / stress**2)
        probability = expit(log_odds)
        posteriors.append(probability)
    predictive = .03 + .85 * probability
    # A pseudocount distributed uniformly prevents an empty state.
    high = np.array(posteriors) + 1 / len(market)
    low = 1 - np.array(posteriors) + 1 / len(market)
    return predictive, predictive * high / high.sum() + (1 - predictive) * low / low.sum()


def tail_mean(loss, mass, tail=.05):
    order = np.argsort(-loss)
    weights = mass[order]
    consumed = np.clip(tail - np.r_[0., np.cumsum(weights)[:-1]], 0., weights)
    return float(consumed @ loss[order] / tail)


def moments(returns, mass):
    mean = mass @ returns
    centered = returns - mean
    covariance = (centered.T * mass) @ centered
    return mean, .8 * covariance + .2 * np.diag(np.diag(covariance))


def mean_variance(mean, covariance, aversion):
    n = len(mean)
    # Daily estimates; shrink each cross-sectional premium 75% to the grand mean.
    premium = .25 * (mean - mean.mean())
    def objective(w):
        return 1000 * (.5 * aversion * w @ covariance @ w - w @ premium)
    def gradient(w):
        return 1000 * (aversion * covariance @ w - premium)
    fit = minimize(objective, np.full(n, 1/n), jac=gradient, method="SLSQP",
                   constraints=[dict(type="eq", fun=lambda w: w.sum()-1, jac=lambda w: np.ones(n))],
                   bounds=[(0, 1)]*n, options=dict(ftol=1e-12, maxiter=300))
    if not fit.success or abs(fit.x.sum()-1) > 1e-8:
        raise ValueError("Mean–variance optimizer failed to satisfy the simplex")
    return fit.x


def risk_parity(covariance):
    n = len(covariance)
    if np.min(np.diag(covariance)) <= 1e-14:
        raise ValueError("Equal risk budgets require positive asset variances")
    scaled = covariance / np.max(np.diag(covariance))
    x = np.ones(n)
    for _ in range(500):
        for j in range(n):
            a = scaled[j, j]
            b = scaled[j] @ x - a*x[j]
            root = np.hypot(b, 2*np.sqrt(a/n))
            # Positive root of a*x² + b*x = 1/n, avoiding cancellation.
            x[j] = 2/(n*(root+b)) if b >= 0 else (root-b)/(2*a)
        if np.max(abs(x*(scaled @ x)-1/n)) < 1e-11:
            break
    weights = x / x.sum()
    contributions = weights * (covariance @ weights)
    if np.max(abs(contributions/contributions.sum() - 1/n)) > 1e-8:
        raise ValueError("Risk contributions failed the equal-budget check")
    return weights


def minimum_cvar(returns):
    """Rockafellar–Uryasev LP, with unbounded loss threshold and nonnegative slacks."""
    count, n = returns.shape
    matrix = hstack([-returns, -np.ones((count, 1)), -eye(count)], format="csr")
    fit = linprog(np.r_[np.zeros(n), 1., np.full(count, 1/(.05*count))],
                  A_ub=matrix, b_ub=np.zeros(count),
                  A_eq=np.r_[np.ones(n), np.zeros(count+1)][None, :], b_eq=[1.],
                  bounds=[(0, 1)]*n + [(None, None)] + [(0, None)]*count, method="highs")
    if not fit.success:
        raise ValueError("Historical CVaR optimization failed")
    weights = fit.x[:n]
    es = tail_mean(-returns @ weights, np.full(count, 1/count))
    if abs(fit.fun - es) > 1e-7:
        raise ValueError("CVaR optimum and independent tail integral disagree")
    return weights


def budgeted(weights, returns, mass, config):
    risk = tail_mean(-returns @ weights, mass)
    exposure = min(config.risky_fraction, config.tail_budget/risk) if risk > 0 else config.risky_fraction
    return weights * exposure


def allocation_study(config, history, frame, cancel=lambda: False, progress=lambda *_: None):
    assets = history["assets"]
    prices = frame[assets].to_numpy(float)
    dates = frame.date.astype(str).tolist()
    start = config.training_returns
    if not 2 <= len(assets) <= 12 or not start + 20 <= len(prices) <= 3000:
        raise ValueError("Use 2–12 assets, at least 20 evaluation sessions and at most 3,000 prices")
    if config.risky_fraction > config.maximum_gross:
        raise ValueError("Risky fraction exceeds maximum gross exposure")
    returns = prices[1:] / prices[:-1] - 1
    mass = np.full(start, 1/start)
    targets, folds = {}, []
    for i in range(start, len(prices)-1, config.refit_every):
        if cancel():
            raise InterruptedError()
        train = returns[i-start:i]
        mean, cov = moments(train, mass)
        rolling = mean_variance(mean, cov, config.risk_aversion)
        if i == start:
            static = rolling.copy()
            cvar = minimum_cvar(train)
        p, conditional = conditional_mass(train)
        mu, sigma = moments(train, conditional)
        state_weights = mean_variance(mu, sigma, config.risk_aversion)
        policies = {"equal": np.full(len(assets), config.risky_fraction/len(assets)),
                    "static_mv": config.risky_fraction * static, "rolling_mv": config.risky_fraction * rolling,
                    "risk_parity": config.risky_fraction * risk_parity(cov), "static_cvar": config.risky_fraction * cvar,
                    "pooled_budget": budgeted(rolling, train, mass, config),
                    "regime_budget": budgeted(state_weights, train, conditional, config)}
        for name, weights in policies.items():
            if name not in targets:
                targets[name] = np.zeros((len(prices), 1, len(assets)))
            targets[name][i:i+config.refit_every, 0] = weights
        folds.append(dict(formation_first=dates[i-start], decision=dates[i], first_execution=dates[i+1],
                          stress_probability=float(p), conditional_es=tail_mean(-train @ policies["regime_budget"], conditional),
                          weights={name: w.tolist() for name, w in policies.items()}))
        progress(i-start, len(prices)-start+len(policies))
    results, curves = {}, [dict(date=d) for d in dates[start:]]
    for index, (name, target) in enumerate(targets.items()):
        account = simulate_account(prices, dates, target, [name], assets, config, start=start, cancel=cancel)
        results[name] = {"metrics": account["metrics"]}
        for row, point in zip(curves, account["equity"]):
            row[name] = point["equity"]
        progress(len(prices)-start+index+1, len(prices)-start+len(targets))
    results["Comparison"] = {"wealth": curves, "decisions": folds}
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+"Regime-conditioned allocation study",
                currency=history["currency"], synthetic=history["synthetic"], assets=assets, results=results,
                charts=[dict(section="Comparison", table="wealth", keys=list(targets), x="date",
                             label="Net portfolio wealth across allocation policies")],
                limitations=ACCOUNT_LIMITATIONS + ["All policies reset to their latest target weights daily. Estimates refit only on scheduled closes. The tail budget constrains the fitted distribution at refit, not realized next-day loss."])
