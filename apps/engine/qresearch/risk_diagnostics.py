"""Tail sufficiency, analytical component risk and dated crisis diagnostics."""
import numpy as np
from scipy.stats import genpareto,norm


def evt_tail(losses,confidence=.99,threshold_quantile=.95,minimum_exceedances=50):
    x=np.asarray(losses,float)
    if x.ndim!=1 or not np.isfinite(x).all() or not 0<threshold_quantile<=confidence<1:
        raise ValueError('Finite loss sample and ordered tail probabilities required')
    threshold=float(np.quantile(x,threshold_quantile))
    excess=x[x>threshold]-threshold
    if len(excess)<minimum_exceedances:
        return dict(available=False,reason='Insufficient tail observations',exceedances=len(excess),required=minimum_exceedances)
    shape,_,scale=genpareto.fit(excess,floc=0)
    if not np.isfinite([shape,scale]).all() or scale<=0 or shape>=1:
        return dict(available=False,reason='No finite fitted expected shortfall',exceedances=len(excess))
    probability=len(excess)/len(x)
    conditional=1-(1-confidence)/probability
    if conditional < -1e-12 or conditional >= 1:
        return dict(available=False,reason='Requested quantile below empirical tail threshold',exceedances=len(excess))
    conditional=max(0.,conditional)
    q=threshold+float(genpareto.ppf(conditional,shape,loc=0,scale=scale))
    es=(q+scale-shape*threshold)/(1-shape)
    return dict(available=True,var=q,es=float(es),shape=float(shape),scale=float(scale),threshold=threshold,
                exceedances=len(excess),assumption='Stationary GPD exceedances; threshold and fit uncertainty are material')


def gaussian_components(returns,weights,confidence=.99,volatility_multiplier=1,correlation=None):
    r=np.asarray(returns,float);w=np.asarray(weights,float)
    if r.ndim!=2 or w.shape!=(r.shape[1],) or len(r)<2 or not np.isfinite(r).all() or not np.isfinite(w).all():
        raise ValueError('Finite common asset panel and matching weights required')
    if not 0<confidence<1 or volatility_multiplier<=0:raise ValueError('Invalid stress')
    mu=r.mean(axis=0);cov=np.atleast_2d(np.cov(r,rowvar=False))*volatility_multiplier**2
    if correlation is not None:
        if not 0<=correlation<=1:raise ValueError('Stress correlation in [0,1] required')
        sd=np.sqrt(np.diag(cov));cov=(1-correlation)*np.diag(sd**2)+correlation*np.outer(sd,sd)
    variance=float(w@cov@w)
    if variance<=0:raise ValueError('Positive portfolio variance required')
    sigma=np.sqrt(variance);z=norm.ppf(confidence);multiplier=norm.pdf(z)/(1-confidence)
    marginal_var=-mu+z*(cov@w)/sigma;marginal_es=-mu+multiplier*(cov@w)/sigma
    return dict(var=float(-mu@w+z*sigma),es=float(-mu@w+multiplier*sigma),
        marginal_var=marginal_var.tolist(),marginal_es=marginal_es.tolist(),
        component_var=(w*marginal_var).tolist(),component_es=(w*marginal_es).tolist(),
        gross=float(abs(w).sum()),net=float(w.sum()),weight_hhi=float(w@w),
        scope='Analytical one-day simple-return Gaussian Euler decomposition; not the lognormal MC forecast')
