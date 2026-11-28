"""Seeded SDE experiments with exact transition and numerical error benchmarks."""
from math import exp, expm1, log, sqrt
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.integrate import quad, solve_ivp


class ProcessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_default=True)
    model: Literal["brownian", "gbm", "ou", "vasicek", "cir", "heston", "merton"] = "gbm"
    seed: int = Field(117, ge=0, le=2**32 - 1)
    paths: int = Field(8192, ge=128, le=65536, multiple_of=2)
    steps: int = Field(64, ge=8, le=512, multiple_of=4)
    years: float = Field(1., ge=.001, le=5)
    spot: float = Field(100., gt=0, le=1_000_000)
    initial_level: float = Field(.03, ge=-2, le=2)
    drift: float = Field(.04, ge=-.5, le=.5)
    volatility: float = Field(.20, ge=0, le=1)
    reversion: float = Field(1.5, ge=.01, le=12)
    long_run_level: float = Field(.04, ge=-2, le=2)
    level_volatility: float = Field(.10, ge=0, le=1)
    initial_variance: float = Field(.04, ge=0, le=1)
    correlation: float = Field(-.6, ge=-1, le=1)
    jump_intensity: float = Field(.4, ge=0, le=4)
    jump_log_mean: float = Field(-.08, ge=-.5, le=.5)
    jump_log_volatility: float = Field(.15, ge=0, le=.5)

    @model_validator(mode="after")
    def numerical_domain(self):
        if self.steps * self.paths > 8_388_608:
            raise ValueError("Use at most 8,388,608 path steps per calculation")
        if self.model in {"cir", "heston"} and self.long_run_level < 0:
            raise ValueError("Square-root processes require a nonnegative long-run level")
        if self.model == "cir" and self.initial_level < 0:
            raise ValueError("CIR requires a nonnegative initial rate")
        if self.model == "cir" and 0 < self.level_volatility < .00001:
            raise ValueError("Use zero for deterministic CIR or level volatility of at least 0.00001")
        return self


def _decay_time(k, t):
    return -expm1(-k*t) / k


def _rate_bond(c):
    """Unit-face discount bond with the supplied coefficients under Q."""
    k, theta, sigma, t = c.reversion, c.long_run_level, c.level_volatility, c.years
    b = _decay_time(k, t)
    integral_mean = theta*t + (c.initial_level-theta)*b
    if c.model == "vasicek":
        variance = sigma**2 * quad(lambda u: _decay_time(k, u)**2, 0, t)[0]
        return exp(-integral_mean + .5*variance)
    # Solve the affine pricing Riccati equations independently of the
    # noncentral chi-square path transition, including the zero-volatility limit.
    def riccati(_, state):
        b, _ = state
        return [1-k*b-.5*sigma**2*b*b, -k*theta*b]
    ode = solve_ivp(riccati, [0, t], [0., 0.], rtol=1e-11, atol=1e-13)
    if not ode.success:
        raise ValueError("CIR discount benchmark did not converge")
    b, log_a = ode.y[:, -1]
    return exp(log_a - b*c.initial_level)


def _cir_step(level, dt, c, rng):
    decay = exp(-c.reversion*dt)
    h = _decay_time(c.reversion, dt)
    if c.level_volatility == 0:
        return level*decay + c.long_run_level*c.reversion*h
    scale = c.level_volatility**2*h/4
    df = 4*c.reversion*c.long_run_level / c.level_volatility**2
    nc = decay*level/scale
    if df > 0:
        return scale * rng.noncentral_chisquare(df, nc)
    # Zero degrees of freedom has an atom at zero. Conditional central
    # chi-square variates with zero Poisson counts are identically zero.
    counts = rng.poisson(nc/2)
    return 2*scale*rng.gamma(counts.astype(float))


def _mean_error(sample, reference):
    mean = float(sample.mean())
    se = float(sample.std(ddof=1) / sqrt(len(sample)))
    return {"sample_mean": mean, "reference_mean": reference, "mean_error": mean-reference, "standard_error": se}


def _reference(c):
    k, theta, sigma, t = c.reversion, c.long_run_level, c.level_volatility, c.years
    if c.model in {"ou", "vasicek", "cir"}:
        b = _decay_time(k, t)
        mean = c.initial_level*exp(-k*t) + theta*k*b
        variance = sigma**2 * _decay_time(2*k, t)
        if c.model == "cir":
            variance = sigma**2 * (c.initial_level*exp(-k*t)*b + .5*theta*k*b*b)
        return mean, variance
    if c.model == "brownian":
        return c.initial_level + c.drift*t, c.volatility**2*t
    mean = c.spot*exp(c.drift*t)
    if c.model == "heston":
        return mean, None
    rate = c.volatility**2
    if c.model == "merton":
        m, s = c.jump_log_mean, c.jump_log_volatility
        # Compound Poisson second cumulant after the martingale compensator.
        rate += c.jump_intensity * (expm1(2*m+2*s*s) - 2*expm1(m+.5*s*s))
    return mean, mean**2 * expm1(rate*t)


def _gbm_study(c, rng, cancel, progress):
    dt = c.years/c.steps
    levels = (4, 2, 1)
    euler = {stride: np.full(c.paths, c.spot) for stride in levels}
    milstein = {stride: initial.copy() for stride, initial in euler.items()}
    increments = {stride: np.zeros(c.paths) for stride in levels}
    brownian = np.zeros(c.paths)
    records = []
    for step in range(c.steps+1):
        if cancel():
            raise InterruptedError()
        t = step*dt
        exact = c.spot * np.exp((c.drift-.5*c.volatility**2)*t + c.volatility*brownian)
        records.append(_path_row(step, t, exact))
        if step == c.steps:
            break
        dw = rng.normal(0, sqrt(dt), c.paths)
        brownian += dw
        for stride in levels:
            increments[stride] += dw
            if (step+1) % stride == 0:
                h, w = stride*dt, increments[stride]
                base = 1 + c.drift*h + c.volatility*w
                euler[stride] *= base
                milstein[stride] *= base + .5*c.volatility**2*(w*w-h)
                w.fill(0.)
        progress(step+1, c.steps)
    rows = []
    for stride in levels:
        rows.append({"steps": c.steps//stride,
                     "euler_rmse": float(np.sqrt(np.mean((euler[stride]-exact)**2))),
                     "milstein_rmse": float(np.sqrt(np.mean((milstein[stride]-exact)**2)))})
    # Known control coefficient cov(S_T,W_T)/T. Compare equal payoff counts.
    mean, variance = _reference(c)
    controlled = exact - c.volatility*mean*brownian
    half = c.paths//2
    mirrored = c.spot*np.exp((c.drift-.5*c.volatility**2)*c.years - c.volatility*brownian[:half])
    anti = (exact[:half]+mirrored)*.5
    estimators = [{"method": label, "payoffs": c.paths, "independent_units": len(sample),
                   **_mean_error(sample, mean)} for label, sample in
                  [("Ordinary", exact), ("Antithetic pairs", anti), ("Brownian control", controlled)]]
    convergence = [{"paths": n, "theoretical_se": sqrt(variance/n),
                    **_mean_error(exact[:n], mean)} for n in (c.paths//4, c.paths//2, c.paths)]
    return exact, records, {"refinement": rows, "estimators": estimators, "sampling": convergence}, {}


def _path_row(step, t, x):
    return {"step": step, "years": t, "path_1": float(x[0]), "path_2": float(x[1]),
            "path_3": float(x[2]), "cross_sectional_mean": float(x.mean())}


def process_study(config: ProcessConfig, cancel=lambda: False, progress=lambda *_: None):
    c = config
    rng = np.random.default_rng(c.seed)
    dt = c.years/c.steps
    rate_model = c.model in {"vasicek", "cir"}
    tables, diagnostics = {}, {}
    if c.model == "gbm":
        x, records, tables, diagnostics = _gbm_study(c, rng, cancel, progress)
    else:
        initial = c.spot if c.model in {"heston", "merton"} else c.initial_level
        x = np.full(c.paths, initial)
        var = np.full(c.paths, c.initial_variance)
        integral = np.zeros(c.paths)
        records = [_path_row(0, 0., x)]
        negative_steps = 0
        shock_sums = np.zeros(5)
        for step in range(1, c.steps+1):
            if cancel():
                raise InterruptedError()
            previous = x
            if c.model == "cir":
                x = _cir_step(x, dt, c, rng)
            elif c.model in {"ou", "vasicek"}:
                decay = exp(-c.reversion*dt)
                innovation_sd = c.level_volatility*sqrt(_decay_time(2*c.reversion, dt))
                x = decay*x + c.long_run_level*(-expm1(-c.reversion*dt)) + innovation_sd*rng.standard_normal(c.paths)
            elif c.model == "brownian":
                x = x + c.drift*dt + c.volatility*rng.normal(0, sqrt(dt), c.paths)
            elif c.model == "merton":
                counts = rng.poisson(c.jump_intensity*dt, c.paths)
                jumps = c.jump_log_mean*counts + c.jump_log_volatility*np.sqrt(counts)*rng.standard_normal(c.paths)
                comp = c.jump_intensity*expm1(c.jump_log_mean+.5*c.jump_log_volatility**2)
                x = x*np.exp((c.drift-comp-.5*c.volatility**2)*dt + c.volatility*rng.normal(0, sqrt(dt), c.paths) + jumps)
            else:
                spot_shock = rng.standard_normal(c.paths)
                var_shock = c.correlation*spot_shock + sqrt(1-c.correlation**2)*rng.standard_normal(c.paths)
                shock_sums += (spot_shock.sum(), var_shock.sum(), (spot_shock**2).sum(),
                               (var_shock**2).sum(), (spot_shock*var_shock).sum())
                usable = np.maximum(var, 0.)
                root = np.sqrt(usable*dt)
                x = x*np.exp((c.drift-.5*usable)*dt + root*spot_shock)
                var = var + c.reversion*(c.long_run_level-usable)*dt + c.level_volatility*root*var_shock
                negative_steps += int(np.count_nonzero(var < 0))
            if rate_model:
                integral += .5*dt*(previous+x)
            records.append(_path_row(step, step*dt, x))
            progress(step, c.steps)
        if rate_model:
            prices = np.exp(-integral)
            tables["discount_bond"] = [_mean_error(prices, _rate_bond(c))]
        if c.model == "heston":
            count = c.paths*c.steps
            sx, sy, sxx, syy, sxy = shock_sums
            diagnostics["shock_correlation"] = float((sxy-sx*sy/count) / sqrt((sxx-sx*sx/count)*(syy-sy*sy/count)))
            diagnostics["negative_variance_step_fraction"] = negative_steps/count
            expected_var = c.long_run_level + (c.initial_variance-c.long_run_level)*exp(-c.reversion*c.years)
            tables["terminal_variance"] = [_mean_error(np.maximum(var, 0.), expected_var)]
        if c.model in {"heston", "cir"}:
            diagnostics["feller_condition"] = 2*c.reversion*c.long_run_level >= c.level_volatility**2
    reference_mean, reference_var = _reference(c)
    metrics = {**_mean_error(x, reference_mean), "sample_variance": float(x.var(ddof=1)),
               "reference_variance": reference_var, **diagnostics}
    charts = [dict(section="Process", table="paths", keys=["path_1","path_2","path_3","cross_sectional_mean"],
                   x="years", label="Synthetic paths and ensemble mean")]
    if c.model == "gbm":
        charts.append(dict(section="Process", table="refinement", keys=["euler_rmse","milstein_rmse"],
                           x="steps", label="Strong terminal RMS error on common Brownian paths"))
        charts.append(dict(section="Process", table="sampling", keys=["standard_error","theoretical_se"],
                           x="paths", label="Sampling precision of the terminal mean"))
    return dict(name=f"SYNTHETIC · {c.model.upper()} stochastic process", synthetic=True,
                results={"Process": dict(metrics=metrics, paths=records, **tables)}, charts=charts,
                limitations=["Model time in years. User-specified scenarios use independent seeded paths. Standard errors measure Monte Carlo sampling noise.",
                             "Vasicek and CIR bond prices assume risk-neutral parameters and use trapezoidal path integration. Heston uses full-truncation Euler variance and a log spot step; both discretizations can introduce bias."])
