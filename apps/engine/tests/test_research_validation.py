import numpy as np
import pytest
from scipy.stats import norm
from qresearch.research_validation import (
    by_adjust, chronological_folds, block_mean_interval, risk_scores, coverage_tests,
)


def test_by_matches_independent_statsmodels_reference():
    from statsmodels.stats.multitest import multipletests
    p = np.array([.001, .2, .03, 1, .002, .03])
    np.testing.assert_allclose(by_adjust(p), multipletests(p, method='fdr_by')[1])
    with pytest.raises(ValueError):
        by_adjust([np.nan])


def test_nested_origins_have_matured_labels_before_every_next_partition():
    folds = list(chronological_folds(180, 60, 20, 15, label_horizon=5, embargo=2))
    assert folds
    prior_end = None
    for f in folds:
        assert f['train'].stop-1+5 < f['validation'].start-2
        assert f['validation'].stop-1+5 < f['test'].start-2
        assert f['test'].stop-1+5 < 180
        if prior_end is not None:
            assert f['test'].start == prior_end
        prior_end = f['test'].stop


def test_joint_score_prefers_true_normal_tail_over_inflated_forecasts():
    # Deterministic quadrature through equiprobable normal quantiles.
    losses = norm.ppf((np.arange(100000)+.5)/100000)
    q = norm.ppf(.95)
    es = norm.pdf(q)/.05
    true = risk_scores(losses, q, es)
    inflated = risk_scores(losses, 2*q, 2*es)
    assert true['fz0'].mean() < inflated['fz0'].mean()
    assert abs(true['es_identification'].mean()) < .001
    with pytest.raises(ValueError):
        risk_scores(losses, q, q/2)


def test_clustering_detected_even_at_exact_unconditional_coverage():
    b = np.zeros(1000, int)
    b[400:450] = 1
    out = coverage_tests(b)
    assert out['kupiec_p'] == pytest.approx(1)
    assert out['independence_p'] < 1e-20
    assert coverage_tests(np.zeros(100))['independence_p'] is None


def test_hac_matches_statsmodels_and_dsr_requires_explicit_assumption():
    from qresearch.research_validation import hac_mean,deflated_sharpe
    from statsmodels.regression.linear_model import OLS
    x=np.random.default_rng(72).normal(size=200)
    x[1:]+=.5*x[:-1]
    result=hac_mean(x,8)
    reference=OLS(x,np.ones((len(x),1))).fit(cov_type='HAC',cov_kwds={'maxlags':8,'use_correction':False})
    assert result['standard_error']==pytest.approx(reference.bse[0])
    assert not deflated_sharpe(x,[.1,.2,.15])['available']
    assert 0<=deflated_sharpe(x,[.1,.2,.15],iid_assumed=True)['probability']<=1


def test_paired_bootstrap_keeps_constant_effect_and_rejects_unpaired_missing():
    out = block_mean_interval(np.full(100, 2.), replications=199)
    assert out['interval'] == [2., 2.]
    with pytest.raises(ValueError):
        block_mean_interval([1, np.nan])
