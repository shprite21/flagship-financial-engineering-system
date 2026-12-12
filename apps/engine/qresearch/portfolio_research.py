"""Common-constraint allocation estimators for chronological comparisons."""
import numpy as np
from scipy.optimize import minimize, linprog
from scipy.sparse import eye, hstack
from .portfolio_design import covariance_estimate, hierarchical_weights
from .allocation_study import risk_parity

POLICIES=('equal','inverse_volatility','minimum_variance','mean_variance',
          'maximum_diversification','risk_parity','hrp','black_litterman','cvar','robust')


def allocate(returns,policy,previous=None,cap=.45,cost_bps=5,holding=21,window_covariance='ledoit_wolf'):
    r=np.asarray(returns,float)
    if r.ndim!=2 or len(r)<30 or not np.isfinite(r).all() or policy not in POLICIES:
        raise ValueError('Finite formation return panel and known policy required')
    n=r.shape[1]
    if not 1/n<=cap<=1 or cost_bps<0 or holding<1:
        raise ValueError('Infeasible cap or invalid costs')
    previous=np.full(n,1/n) if previous is None else np.asarray(previous,float)
    if previous.shape!=(n,) or not np.isfinite(previous).all():
        raise ValueError('Invalid preceding weights')
    cov,shrink=covariance_estimate(r,window_covariance,.94)
    sd=np.sqrt(np.diag(cov)); mu=r.mean(axis=0)
    constraints=[dict(type='eq',fun=lambda w:w.sum()-1)]
    bounds=[(0,cap)]*n
    solve=lambda objective:minimize(objective,np.full(n,1/n),method='SLSQP',bounds=bounds,
        constraints=constraints,options={'maxiter':500,'ftol':1e-12})
    if policy=='cvar':
        count=len(r)
        matrix=hstack([-r,-np.ones((count,1)),-eye(count)],format='csr')
        fit=linprog(np.r_[np.zeros(n),1.,np.full(count,1/(.05*count))],A_ub=matrix,b_ub=np.zeros(count),
            A_eq=np.r_[np.ones(n),np.zeros(count+1)][None,:],b_eq=[1.],
            bounds=bounds+[(None,None)]+[(0,None)]*count,method='highs')
        w=fit.x[:n] if fit.success else None
    else:
        raw=None
        if policy=='equal': raw=np.full(n,1/n)
        if policy=='inverse_volatility': raw=(1/sd)/(1/sd).sum()
        if policy=='risk_parity': raw=risk_parity(cov)
        if policy=='hrp': raw=hierarchical_weights(cov)
        cost=lambda w:cost_bps/10000/holding*np.abs(w-previous).sum()
        if raw is not None:
            objective=lambda w:np.sum((w-raw)**2)
        elif policy=='minimum_variance': objective=lambda w:1000*(w@cov@w)
        elif policy=='maximum_diversification': objective=lambda w:-(w@sd)/np.sqrt(max(w@cov@w,1e-16))
        elif policy=='black_litterman':
            # Neutral no-view control: equilibrium prior from equal market weights.
            # No unsupported subjective or future-data views are invented.
            prior=4*cov@np.full(n,1/n)
            objective=lambda w:1000*(2*w@cov@w-prior@w+cost(w))
        elif policy=='robust':
            objective=lambda w:1000*(2*w@cov@w-mu@w+np.sqrt(max(w@cov@w,0)/len(r))+cost(w))
        else: objective=lambda w:1000*(2*w@cov@w-mu@w+cost(w))
        fit=solve(objective); w=fit.x if fit.success else None
    if w is None or not np.isfinite(w).all() or abs(w.sum()-1)>1e-7 or w.min()<-1e-8 or w.max()>cap+1e-8:
        raise ValueError(f'{policy}: optimizer failed common constraints: {fit.message}')
    return w,dict(shrinkage=shrink,annual_predicted_volatility=float(np.sqrt(w@cov@w*252)),
        concentration=float(w@w),largest_weight=float(w.max()),
        turnover_target=float(np.abs(w-previous).sum()),covariance=cov.tolist(),
        component_variance=(w*(cov@w)).tolist())
