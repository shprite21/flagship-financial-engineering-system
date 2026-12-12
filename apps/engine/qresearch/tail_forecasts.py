"""Matched rolling multivariate tail forecasts, with no future calibration."""
import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from .risk_simulation import covariance_factor, tail_losses
from .portfolio_design import covariance_estimate
from .econometrics import fit_variance, _filter

MODELS = ('gaussian', 'historical', 'student', 'ewma', 'filtered_historical',
          'shrinkage', 'garch', 'block_bootstrap')


def forecast_samples(log_returns, *, paths=10000, horizon=1, seed=53021,
                     decay=.94, student_df=5, block=5):
    """Equal initial dollar exposures held for horizon; log-return input.

    Student innovations share a scale mixture across assets, inducing tail
    dependence. GARCH is marginal Gaussian with sample residual correlation.
    Filtered history uses strictly lagged EWMA scales; initial 20 rows are
    initialization only. Block bootstrap retains contiguous cross-asset vectors.
    """
    r = np.asarray(log_returns, float)
    if r.ndim != 2 or len(r) < 60 or not np.isfinite(r).all():
        raise ValueError('At least 60 finite multivariate returns required')
    if not 1 <= horizon <= 21 or paths < 100 or not 0 < decay < 1 or student_df <= 2:
        raise ValueError('Invalid forecast configuration')
    n, k = r.shape
    mean = r.mean(axis=0)
    centered = r-mean
    cov = np.atleast_2d(np.cov(r, rowvar=False))
    _, factor, _ = covariance_factor(cov)
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((paths, horizon, k))
    # Common random numbers across parametric models, independently seeded resampling.
    gaussian = mean+z@factor.T
    scale = np.sqrt((student_df-2)/rng.chisquare(student_df, (paths, horizon, 1)))
    student = mean+(z@factor.T)*scale
    ewma_cov, _ = covariance_estimate(r, 'ewma', decay)
    shrink_cov, _ = covariance_estimate(r, 'ledoit_wolf', decay)
    ewma = mean+z@covariance_factor(ewma_cov)[1].T
    shrinkage = mean+z@covariance_factor(shrink_cov)[1].T
    indices = rng.integers(n, size=(paths, horizon))
    historical = r[indices]
    starts = rng.integers(n, size=(paths, int(np.ceil(horizon/block))))
    block_indices = ((starts[..., None]+np.arange(block)) % n).reshape(paths, -1)[:, :horizon]
    boot = r[block_indices]
    # Zero-mean second moments avoid using later observations in scale initialization.
    h = np.maximum(np.mean(r[:20]**2, axis=0), 1e-16)
    standardized = []
    for observed in r[20:]:
        standardized.append(observed/np.sqrt(h))
        h = decay*h+(1-decay)*observed**2
    residuals = np.asarray(standardized)
    residuals -= residuals.mean(axis=0)
    residuals /= np.maximum(residuals.std(axis=0, ddof=1), 1e-12)
    sampled = residuals[rng.integers(len(residuals), size=(paths, horizon))]
    filtered = np.empty_like(sampled)
    dynamic_h = np.broadcast_to(h, (paths, k)).copy()
    for step in range(horizon):
        filtered[:, step] = sampled[:, step]*np.sqrt(dynamic_h)
        dynamic_h = decay*dynamic_h+(1-decay)*filtered[:, step]**2
    fits = [fit_variance(centered[:, j]**2) for j in range(k)]
    historical_h = np.column_stack([_filter(centered[:, j]**2, f['omega'], f['alpha'], f['beta'], f['target'])[:-1]
                                   for j, f in enumerate(fits)])
    standardized_garch = centered/np.sqrt(historical_h)
    corr = np.atleast_2d(np.corrcoef(standardized_garch, rowvar=False))
    shocks = z@covariance_factor(corr)[1].T
    gh = np.broadcast_to([f['next_variance'] for f in fits], (paths, k)).copy()
    garch = np.empty_like(z)
    for step in range(horizon):
        innovation = shocks[:, step]*np.sqrt(gh)
        garch[:, step] = mean+innovation
        gh = np.array([f['omega'] for f in fits])+innovation**2*np.array([f['alpha'] for f in fits])+gh*np.array([f['beta'] for f in fits])
    simulations = dict(gaussian=gaussian, historical=historical, student=student,
                       ewma=ewma, filtered_historical=filtered, shrinkage=shrinkage,
                       garch=garch, block_bootstrap=boot)
    return {name: -np.expm1(draws.sum(axis=1)).mean(axis=1) for name, draws in simulations.items()}


def forecast(log_returns, confidences=(.95, .99), **kwargs):
    samples = forecast_samples(log_returns, **kwargs)
    return {name: {str(c): dict(zip(('var', 'es'), tail_losses(losses, c)))
                   for c in confidences} for name, losses in samples.items()}


class TailForecastConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    history_id: str = ''
    window: int = Field(252, ge=60, le=756)
    observations: int = Field(126, ge=20, le=1510)
    paths: int = Field(10000, ge=1000, le=20000)
    seed: int = Field(53021, ge=0, le=2**32-1)


def tail_forecast_study(config, history, frame, cancel=lambda:False, progress=lambda *_:None):
    from .research_validation import risk_scores, coverage_tests
    prices=frame[history['assets']].to_numpy(float)
    if not np.isfinite(prices).all() or (prices<=0).any():
        raise ValueError('Complete positive prices required')
    returns=np.diff(np.log(prices),axis=0)
    start=len(returns)-config.observations
    if start<config.window:
        raise ValueError('Insufficient history for requested calibration and scoring')
    rows=[]
    for i in range(start,len(returns)):
        if cancel():
            raise InterruptedError()
        predictions=forecast(returns[i-config.window:i],paths=config.paths,seed=config.seed)
        actual=float(-np.expm1(returns[i]).mean())
        for model,levels in predictions.items():
            for level,values in levels.items():
                rows.append(dict(date=str(frame.date.iloc[i+1]),information_through=str(frame.date.iloc[i]),
                    model=model,confidence=float(level),actual=actual,**values))
        progress(i-start+1,config.observations)
    summary=[]
    for model in MODELS:
        for c in [.95,.99]:
            selected=[r for r in rows if r['model']==model and r['confidence']==c]
            actual=np.array([r['actual'] for r in selected])
            var=np.array([r['var'] for r in selected]); es=np.array([r['es'] for r in selected])
            tests=coverage_tests(actual>var,c)
            scores=risk_scores(actual,var,es,c)
            summary.append(dict(model=model,confidence=c,breach_rate=tests['rate'],
                conditional_coverage_p=tests['conditional_coverage_p'],
                fz0=float(scores['fz0'].mean()),quantile_loss=float(scores['quantile'].mean()),
                es_identification=float(scores['es_identification'].mean())))
    return dict(name='Exploratory rolling tail-risk comparison',synthetic=history['synthetic'],
        results={'Tail forecasts':{'observations':rows,'comparison':summary}},charts=[],
        limitations=['All models use identical preceding windows and hypothetical equal-dollar exposures.',
          'Previously inspected historical periods are development evidence. No model is promoted automatically.',
          'Asymptotic coverage tests are unreliable with sparse transitions; a nonrejection is not proof of calibration.',
          'Student degrees of freedom 5 and EWMA decay .94 are fixed research assumptions.',
          'One-day bootstrap and historical resampling differ only through simulation noise.'])
