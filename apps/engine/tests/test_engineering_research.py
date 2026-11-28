import numpy as np
import pandas as pd
import pytest
from scipy.stats import chi2

from qresearch.allocation_study import (AllocationConfig, allocation_study, conditional_mass,
                                        mean_variance, minimum_cvar, moments, risk_parity, tail_mean)
from qresearch.coverage import CoverageConfig, breach_tests, coverage_study
from qresearch.option_methods import MethodsConfig, european_pde, implied, lattice, monte_carlo
from qresearch.options import values
from qresearch.term_structure import CurveConfig, curve_study, discount_curve


def synthetic():
    r = np.random.default_rng(73).normal(0,.01,(150,3))
    frame = pd.DataFrame(100*np.exp(np.cumsum(r,axis=0)),columns=list("ABC"))
    frame["date"] = pd.bdate_range("2010-01-01",periods=len(frame)).strftime("%Y-%m-%d")
    return {"assets": list("ABC"), "synthetic":True, "currency":"USD"}, frame


def test_optimizer_against_independent_convex_formulations():
    import cvxpy as cp
    returns = np.random.default_rng(31).normal(0,.01,(125,4))
    w = cp.Variable(4)
    simplex = [w >= 0, cp.sum(w)==1]
    ref = cp.Problem(cp.Minimize(cp.cvar(-returns@w,.95)),simplex)
    ref.solve(solver="CLARABEL")
    native = minimum_cvar(returns)
    assert tail_mean(-returns@native,np.full(125,1/125)) == pytest.approx(ref.value,abs=1e-7)
    mean, cov = moments(returns,np.full(125,1/125))
    ref = cp.Problem(cp.Minimize(1000*(4*cp.quad_form(w,cov)-.25*mean@w)),simplex)
    ref.solve(solver="CLARABEL")
    assert mean_variance(mean,cov,8) == pytest.approx(w.value,abs=1e-5)
    sigma = np.array([.1,.2,.3])
    assert risk_parity(np.diag(sigma**2)) == pytest.approx((1/sigma)/(1/sigma).sum(),abs=1e-8)
    assert risk_parity(np.full((3,3),.02)+np.eye(3)*.03) == pytest.approx(np.full(3,1/3),abs=1e-8)
    with pytest.raises(ValueError):
        risk_parity(np.zeros((2,2)))


def test_study_timing_tail_budget_and_future_mutation():
    history, frame = synthetic()
    cfg = AllocationConfig(training_returns=80,refit_every=15)
    result = allocation_study(cfg,history,frame)["results"]["Comparison"]
    changed = frame.copy()
    changed.loc[131:,"A"] *= 1.7
    other = allocation_study(cfg,history,changed)["results"]["Comparison"]
    assert result["wealth"][:51] == other["wealth"][:51]
    for left,right in zip(result["decisions"],other["decisions"]):
        assert left["decision"] < left["first_execution"]
        assert left["conditional_es"] <= cfg.tail_budget+1e-10
        if left["decision"] < frame.date.iloc[131]:
            assert left == right
    p,m = conditional_mass(np.zeros((80,2)))
    assert m.sum() == pytest.approx(1)
    assert 0 < p < 1 and np.all(m>0)


def test_coverage_hand_likelihood_and_temporal_alignment():
    hits = [0,0,1,1,0,0,1,0,0]
    stats = breach_tests(hits,.1)
    assert stats["transitions"] == [[3,2],[2,1]]
    ref = 2*np.log(((3/9)**3*(6/9)**6)/(.1**3*.9**6))
    assert stats["kupiec_p"] == pytest.approx(chi2.sf(ref,1))
    assert breach_tests([0]*30,.05)["independence_p"] is None
    assert breach_tests([1]*30,.05)["kupiec_lr"] == pytest.approx(-60*np.log(.05))
    h,f = synthetic()
    c = CoverageConfig(window=80)
    one = coverage_study(c,h,f)["results"]["Forecasts"]["observations"]
    f.loc[81,"A"] *= .75
    two = coverage_study(c,h,f)["results"]["Forecasts"]["observations"]
    assert one[0]["actual"] != two[0]["actual"]
    assert one[0]["gaussian_var"] == two[0]["gaussian_var"]
    assert one[0]["information_through"] < one[0]["date"]


@pytest.mark.parametrize("side",["call","put"])
def test_price_convergence_and_implied_volatility(side):
    c = MethodsConfig(option_type=side,rate=.05)
    analytic = values(100,100,1,.05,.2,side)["price"]
    for tri in [True, False]:
        european,american = lattice(c,256,tri)
        assert abs(european-analytic) < .012
        assert american+1e-10 >= european
        if side=="call":
            assert european == pytest.approx(american,abs=1e-8)
        else:
            assert american > european+.2
    assert abs(european_pde(c,256)-analytic) < .02
    assert implied(c,analytic) == pytest.approx(.2,abs=1e-9)
    mc = monte_carlo(c)
    assert abs(mc["control_price"]-analytic) < 4*mc["control_se"]
    assert mc["control_se"] < mc["antithetic_se"]
    with pytest.raises(ValueError):
        implied(c,150)


def test_curve_par_repricing_negative_rates_and_parallel_sensitivity():
    c = CurveConfig(par_yields=[-.01]*10,bond_coupon=0,shock_bp=0)
    df = discount_curve(c.par_yields,2)
    assert df == pytest.approx((1-.01/2)**-np.arange(1,11))
    metrics = curve_study(c)["results"]["Curve"]["metrics"]
    assert metrics["price"] == pytest.approx(100*df[-1])
    assert metrics["nominal_ytm"] == pytest.approx(-.01)
    assert metrics["parallel_zero_duration"] == pytest.approx(5)
    assert metrics["parallel_zero_convexity"] == pytest.approx(25)
    def shock(bp):
        return curve_study(c.model_copy(update={"shock_bp":bp}))["results"]["Curve"]["metrics"]["stressed_price"]
    assert (shock(-.1)-shock(.1))/.2 == pytest.approx(metrics["dv01"],rel=1e-7)
    with pytest.raises(ValueError):
        discount_curve([-.1]*59+[.5],1)
