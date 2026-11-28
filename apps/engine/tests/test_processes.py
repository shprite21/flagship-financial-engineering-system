import math

import numpy as np
import pytest
from pydantic import ValidationError
from scipy.stats import ncx2

from qresearch.processes import ProcessConfig, _cir_step, process_study


def result(**kwargs):
    return process_study(ProcessConfig(**kwargs))["results"]["Process"]


@pytest.mark.parametrize("model", ["brownian", "gbm", "ou", "vasicek", "cir", "heston", "merton"])
def test_reference_means_and_deterministic_replay(model):
    args = dict(model=model, paths=4096, steps=64)
    study = result(**args)
    assert result(**args) == study
    metrics = study["metrics"]
    assert abs(metrics["mean_error"]) < 5*metrics["standard_error"]
    if metrics["reference_variance"] is not None:
        assert metrics["sample_variance"] == pytest.approx(metrics["reference_variance"], rel=.15)
    if model == "heston":
        variance = study["terminal_variance"][0]
        assert abs(variance["mean_error"]) < 5*variance["standard_error"]
        assert metrics["shock_correlation"] == pytest.approx(-.6, abs=.005)
    if model in {"cir", "vasicek"}:
        price = study["discount_bond"][0]
        assert abs(price["mean_error"]) < 5*price["standard_error"]+.00001
    assert len(study["paths"]) == 65
    assert study["paths"][-1]["years"] == 1.


def test_gbm_refinement_and_variance_reduction():
    study = result(paths=32768, steps=64, seed=901)
    rows = study["refinement"]
    # Empirical two-refinement slopes on identical Brownian paths.
    for metric, lower, upper in [("milstein_rmse", .9, 1.1), ("euler_rmse", .4, .6)]:
        assert lower < math.log(rows[0][metric]/rows[-1][metric], 4) < upper
    plain, paired, controlled = study["estimators"]
    assert all(r["payoffs"] == 32768 for r in (plain, paired, controlled))
    assert paired["independent_units"] == 16384
    assert max(paired["standard_error"], controlled["standard_error"]) < plain["standard_error"]*.3
    for r in (paired, controlled):
        assert abs(r["mean_error"]) < 5*r["standard_error"]
    sampling = study["sampling"]
    assert sampling[0]["theoretical_se"] == pytest.approx(2*sampling[-1]["theoretical_se"])
    assert sampling[-1]["standard_error"] == pytest.approx(sampling[-1]["theoretical_se"], rel=.05)


def test_cir_exact_transition_quantiles_and_boundary_atom():
    c = ProcessConfig(model="cir", initial_level=.01, long_run_level=.02, level_volatility=.4)
    n, dt = 65536, .5
    sample = _cir_step(np.full(n, c.initial_level), dt, c, np.random.default_rng(42))
    decay = math.exp(-c.reversion*dt)
    scale = c.level_volatility**2 * (1-decay)/(4*c.reversion)
    ref = ncx2(df=4*c.reversion*c.long_run_level/c.level_volatility**2, nc=c.initial_level*decay/scale)
    for percentile in [.1, .5, .9]:
        assert (sample <= scale*ref.ppf(percentile)).mean() == pytest.approx(percentile, abs=.006)
    zero_level = c.model_copy(update={"long_run_level": 0})
    sample = _cir_step(np.full(n, c.initial_level), dt, zero_level, np.random.default_rng(42))
    assert (sample == 0).mean() == pytest.approx(math.exp(-c.initial_level*decay/(2*scale)), abs=.006)


def test_rate_bond_analytic_constant_rate_and_negative_vasicek():
    for model, r in [("vasicek", -.02), ("cir", .03)]:
        study = result(model=model, paths=128, steps=8, initial_level=r, long_run_level=r, level_volatility=0.)
        bond = study["discount_bond"][0]
        assert bond["sample_mean"] == pytest.approx(math.exp(-r), abs=1e-12)
        assert bond["reference_mean"] == pytest.approx(math.exp(-r), abs=1e-12)


def test_cir_bond_riccati_solution_against_exponential_affine_closed_form():
    k, theta, sigma, r, t = .7, .04, .3, .025, 3.
    g = math.sqrt(k*k + 2*sigma*sigma)
    growth = math.expm1(g*t)
    denominator = (g+k)*growth + 2*g
    a = (2*g*math.exp((k+g)*t/2)/denominator)**(2*k*theta/sigma**2)
    benchmark = a*math.exp(-2*growth*r/denominator)
    report = result(model="cir", reversion=k, long_run_level=theta,
                    level_volatility=sigma, initial_level=r, years=t, paths=128, steps=8)
    assert report["discount_bond"][0]["reference_mean"] == pytest.approx(benchmark, abs=2e-12)


def test_merton_compensated_mean_and_heston_constant_variance():
    study = result(model="merton", jump_intensity=2, jump_log_mean=.15, jump_log_volatility=.1)
    assert study["metrics"]["sample_mean"] == pytest.approx(100*math.exp(.04), abs=2.)
    for rho in (-1., 1.):
        study = result(model="heston", initial_variance=0., long_run_level=0., correlation=rho, steps=8, paths=128)
        assert study["metrics"]["sample_mean"] == pytest.approx(100*math.exp(.04))
        assert study["metrics"]["negative_variance_step_fraction"] == 0.
        assert study["metrics"]["shock_correlation"] == pytest.approx(rho, abs=1e-12)


def test_even_paths_work_bounds_and_model_domain_guards():
    for fields in [dict(paths=129), dict(paths=65536, steps=512), dict(model="cir", initial_level=-.03),
                   dict(model="heston", long_run_level=-.1), dict(reversion=0.), dict(correlation=1.01)]:
        with pytest.raises(ValidationError):
            ProcessConfig(**fields)
    with pytest.raises(InterruptedError):
        process_study(ProcessConfig(), cancel=lambda: True)
