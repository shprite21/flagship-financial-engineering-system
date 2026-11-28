"""Independent convergence checks for constant-rate, no-dividend vanilla options."""
from math import exp, expm1, log, sqrt

import numpy as np
from pydantic import Field
from scipy.linalg import solve_banded
from scipy.optimize import brentq

from .options import PricingConfig, values


class MethodsConfig(PricingConfig):
    maturity_years: float = Field(1, gt=0, le=5)
    volatility: float = Field(.2, gt=0, le=1)
    steps: int = Field(128, ge=16, le=512)
    pairs: int = Field(8192, ge=256, le=100_000)
    seed: int = Field(1729, ge=0, le=2**32-1)
    observed_premium: float | None = Field(None, ge=0)


def lattice(c, steps, trinomial=False):
    dt = c.maturity_years / steps
    sub = 2 if trinomial else 1
    jump = c.volatility * sqrt(dt/sub)
    p = expm1(c.rate*dt/sub+jump) / expm1(2*jump)
    if not 0 < p < 1:
        raise ValueError("Lattice probabilities violate no-arbitrage. Increase steps or revise input rates and volatility")
    sign = 1 if c.option_type == "call" else -1
    def payoff(i):
        nodes = c.spot * np.exp(np.arange(-sub*i, sub*i+1, 2)*jump)
        return np.maximum(sign*(nodes-c.strike), 0)
    european = american = payoff(steps)
    discount = exp(-c.rate*dt)
    def roll(v):
        if trinomial:
            return discount*((1-p)**2*v[:-2]+2*p*(1-p)*v[1:-1]+p*p*v[2:])
        return discount*((1-p)*v[:-1]+p*v[1:])
    for i in reversed(range(steps)):
        european = roll(european)
        american = np.maximum(payoff(i), roll(american))
    return float(european[0]), float(american[0])


def european_pde(c, steps):
    """Backward Euler on a log-price grid, with implicit tridiagonal solves."""
    width = max(1., abs(log(c.strike/c.spot))+abs(c.rate)*c.maturity_years+
                7*c.volatility*sqrt(c.maturity_years))
    dx, dt = width/steps, c.maturity_years/steps
    spots = c.spot * np.exp(np.arange(-steps, steps+1)*dx)
    drift = c.rate-.5*c.volatility**2
    # Upwind the drift only when central differences would lose monotonicity.
    diffusion = max(.5*c.volatility**2/dx**2, abs(drift)/(2*dx))
    left, right = diffusion-drift/(2*dx), diffusion+drift/(2*dx)
    band = np.zeros((3, len(spots)-2))
    band[0, 1:], band[1], band[2, :-1] = -dt*right, 1+dt*(left+right+c.rate), -dt*left
    sign = 1 if c.option_type == "call" else -1
    interior = np.maximum(sign*(spots[1:-1]-c.strike), 0.)
    for i in range(1, steps+1):
        parity = spots[[0, -1]] - c.strike*exp(-c.rate*i*dt)
        bounds = np.maximum(sign*parity, 0)
        interior[0] += dt*left*bounds[0]
        interior[-1] += dt*right*bounds[1]
        interior = solve_banded((1, 1), band, interior)
    return float(interior[steps-1])


def monte_carlo(c):
    rng = np.random.default_rng(c.seed)
    discount = exp(-c.rate*c.maturity_years)
    sign = 1 if c.option_type == "call" else -1
    def pairs(n):
        z = rng.standard_normal(n)
        log_center = (c.rate-.5*c.volatility**2)*c.maturity_years
        terminal = c.spot * np.exp(log_center + c.volatility*sqrt(c.maturity_years)*np.array([z,-z]))
        return discount*np.maximum(sign*(terminal-c.strike), 0).mean(axis=0), discount*terminal.mean(axis=0)
    y, x = pairs(1024)
    beta = np.cov(x, y, ddof=1)[0, 1]/np.var(x, ddof=1) if np.var(x) > 1e-20 else 0.
    y, x = pairs(c.pairs)
    adjusted = y-beta*(x-c.spot)
    return dict(antithetic_price=float(y.mean()), control_price=float(adjusted.mean()),
                antithetic_se=float(y.std(ddof=1)/sqrt(c.pairs)),
                control_se=float(adjusted.std(ddof=1)/sqrt(c.pairs)), pilot_pairs=1024, evaluation_pairs=c.pairs)


def implied(c, premium):
    def residual(vol):
        return values(c.spot,c.strike,c.maturity_years,c.rate,vol,c.option_type)["price"]-premium
    if residual(0.) == 0:
        return 0.
    if residual(0.) > 0 or residual(10.) <= 0:
        raise ValueError("Premium is outside the identifiable implied-volatility bracket [0, 10]")
    return float(brentq(residual, 0., 10., xtol=1e-12))


def option_methods(c, cancel=lambda: False, progress=lambda *_: None):
    analytic = values(c.spot,c.strike,c.maturity_years,c.rate,c.volatility,c.option_type)
    rows = []
    for i, steps in enumerate([c.steps//4, c.steps//2, c.steps]):
        if cancel():
            raise InterruptedError()
        euro, american = lattice(c, steps)
        tri, american_tri = lattice(c, steps, True)
        pde = european_pde(c, steps)
        rows.append(dict(steps=steps, binomial=euro, trinomial=tri, implicit_pde=pde, american=american,
                         american_trinomial=american_tri, binomial_error=euro-analytic["price"],
                         trinomial_error=tri-analytic["price"], pde_error=pde-analytic["price"]))
        progress(i+1, 4)
    metrics = dict(**analytic, **monte_carlo(c))
    if c.observed_premium is not None:
        metrics["implied_volatility"] = implied(c, c.observed_premium)
    progress(4, 4)
    return dict(name="Vanilla option numerical convergence", synthetic=True,
                results={"Convergence": {"metrics": metrics, "refinements": rows}},
                charts=[dict(section="Convergence", table="refinements", keys=["binomial_error","trinomial_error","pde_error"],
                             x="steps", label="European price error versus analytic BSM (currency per unit)")],
                limitations=["Model exercise dates lie on the lattice. The PDE and Monte Carlo value European claims. Risk-neutral constant coefficients and zero dividends are assumed. Monte Carlo error uses independent antithetic pairs."])
