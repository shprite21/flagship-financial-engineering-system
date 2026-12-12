"""Explicitly scoped inference for exploratory chronological research.

Losses use positive-loss convention. FZ0 is defined only for positive ES.
Likelihood-ratio p-values are asymptotic, not finite-sample guarantees.
"""
import numpy as np
from scipy.stats import norm
from .coverage import breach_tests


def by_adjust(pvalues):
    """Benjamini–Yekutieli adjustment under arbitrary test dependence."""
    p = np.asarray(pvalues, float)
    if p.ndim != 1 or not np.isfinite(p).all() or ((p < 0) | (p > 1)).any():
        raise ValueError('Finite p-values in [0,1] required')
    if not len(p):
        return p.copy()
    order = np.argsort(p)
    n = len(p)
    scaled = p[order] * n * np.sum(1 / np.arange(1, n+1)) / np.arange(1, n+1)
    result = np.empty(n)
    result[order] = np.minimum(1, np.minimum.accumulate(scaled[::-1])[::-1])
    return result


def chronological_folds(n, train, validation, test, label_horizon=1, embargo=0):
    """Rolling nested partitions, with all labels maturing before the next split.

    Indices are origins; labels cover origin+1 through origin+label_horizon.
    Returned slices exclude the right endpoint. Embargo is an additional gap.
    """
    if any(not isinstance(x, int) for x in (n, train, validation, test, label_horizon, embargo)):
        raise ValueError('Integer session counts required')
    if min(train, validation, test, label_horizon) < 1 or embargo < 0:
        raise ValueError('Invalid partition lengths')
    gap = label_horizon + embargo
    start = train + validation + 2*gap
    while start + label_horizon < n:
        stop = min(start + test, n-label_horizon)
        yield dict(train=slice(start-validation-2*gap-train, start-validation-2*gap),
                   validation=slice(start-validation-gap, start-gap), test=slice(start, stop))
        start += test


def block_mean_interval(values, block=20, replications=1999, seed=1729, confidence=.95):
    """Circular paired block bootstrap; pass per-date candidate-minus-control loss."""
    x = np.asarray(values, float)
    if x.ndim != 1 or len(x) < 2 or not np.isfinite(x).all():
        raise ValueError('At least two finite paired observations required')
    if not 1 <= block <= len(x) or replications < 99 or not 0 < confidence < 1:
        raise ValueError('Invalid bootstrap settings')
    rng = np.random.default_rng(seed)
    estimates = np.empty(replications)
    for i in range(replications):
        starts = rng.integers(len(x), size=int(np.ceil(len(x)/block)))
        indices = ((starts[:, None]+np.arange(block)) % len(x)).ravel()[:len(x)]
        estimates[i] = x[indices].mean()
    alpha = (1-confidence)/2
    return dict(mean=float(x.mean()), interval=np.quantile(estimates, [alpha, 1-alpha]).tolist(),
                block=block, replications=replications, seed=seed, observations=len(x),
                scope='conditional on fitted specifications and inspected sample; exploratory')


def risk_scores(loss, var, es, confidence=.95):
    loss, var, es = np.broadcast_arrays(np.asarray(loss, float), np.asarray(var, float), np.asarray(es, float))
    if not 0 < confidence < 1 or not all(np.isfinite(a).all() for a in (loss, var, es)):
        raise ValueError('Finite forecasts/outcomes and confidence in (0,1) required')
    if (es <= 0).any() or (es < var).any():
        raise ValueError('FZ0 requires positive upper-tail ES at least as large as VaR')
    breach = loss > var
    tail = 1-confidence
    return dict(quantile=(confidence-(loss < var))*(loss-var),
                fz0=breach*(loss-var)/(tail*es)+var/es+np.log(es)-1,
                es_identification=es-var-breach*(loss-var)/tail)


def coverage_tests(breaches, confidence=.95):
    """Reuse the established coverage engine with a confidence-level interface."""
    out = breach_tests(breaches, 1-confidence)
    out['transition_counts'] = out.pop('transitions')
    out['inference'] = 'asymptotic; sparse transitions require caution; overlapping horizons require separate dependence treatment'
    return out


def hac_mean(values,lag=20):
    """Newey–West/Bartlett asymptotic uncertainty for a chronological mean."""
    x=np.asarray(values,float)
    if x.ndim!=1 or len(x)<3 or not np.isfinite(x).all() or not 0<=lag<len(x):
        raise ValueError('Finite chronological sample and valid lag required')
    centered=x-x.mean();n=len(x)
    long_run=float(centered@centered/n)
    for k in range(1,lag+1):
        long_run+=2*(1-k/(lag+1))*float(centered[k:]@centered[:-k]/n)
    se=float(np.sqrt(max(0,long_run)/n))
    z=float(x.mean()/se) if se>0 else None
    return dict(mean=float(x.mean()),standard_error=se,z=z,
        two_sided_p=float(2*norm.sf(abs(z))) if z is not None else None,
        lag=lag,observations=n,assumption='asymptotic weak dependence; not a finite-sample or selection-adjusted test')


def deflated_sharpe(returns,trial_daily_sharpes,*,iid_assumed=False):
    """Bailey–Lopez de Prado diagnostic; never silently assume IID observations.

    Number of attempted specifications is a conservative reference, not an
    estimate of effective independent trials. Correlated attempts remain visible.
    """
    from scipy.stats import skew,kurtosis
    r=np.asarray(returns,float);trials=np.asarray(trial_daily_sharpes,float)
    if r.ndim!=1 or len(r)<4 or trials.ndim!=1 or len(trials)<2 or not np.isfinite(r).all() or not np.isfinite(trials).all():
        raise ValueError('Returns and complete finite trial Sharpe distribution required')
    if not iid_assumed:
        return dict(available=False,reason='IID return assumption not established; use dependence-aware paired inference',attempted_specifications=len(trials))
    sd=r.std(ddof=1)
    if sd<=1e-12:return dict(available=False,reason='Zero return variance')
    sr=r.mean()/sd;n=len(trials);gamma=.5772156649015329
    benchmark=trials.std(ddof=1)*((1-gamma)*norm.ppf(1-1/n)+gamma*norm.ppf(1-1/(n*np.e)))
    denominator=1-skew(r,bias=False)*sr+(kurtosis(r,fisher=False,bias=False)-1)*sr**2/4
    if denominator<=0:return dict(available=False,reason='Invalid moment approximation')
    probability=norm.cdf((sr-benchmark)*np.sqrt(len(r)-1)/np.sqrt(denominator))
    return dict(available=True,probability=float(probability),daily_sharpe=float(sr),benchmark_daily_sharpe=float(benchmark),
        attempted_specifications=n,assumption='IID approximation explicitly requested; trial dependence not estimated; not confirmatory')
