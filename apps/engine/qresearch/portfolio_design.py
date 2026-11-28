"""Constrained portfolio designs on a common covariance and annual simple-return scale."""
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform


class View(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    exposure: dict[str,float]
    annual_excess_return: float = Field(ge=-2,le=2)
    uncertainty: float = Field(gt=.00001,le=2)


class Group(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    assets: list[str] = Field(min_length=1,max_length=12)
    gross_cap: float = Field(gt=0,le=2)


class DesignConfig(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    history_id: str=""
    covariance: Literal["sample","ewma","ledoit_wolf","one_factor"]="ledoit_wolf"
    window: int=Field(126,ge=30,le=756)
    ewma_decay: float=Field(.97,gt=.5,lt=1)
    risk_aversion: float=Field(4,gt=0,le=100)
    max_weight: float=Field(1,gt=0,le=2)
    long_only: bool=True
    gross_cap: float=Field(1,ge=1,le=2)
    group_limits: list[Group]=Field(default_factory=list,max_length=20)
    equilibrium_weights: dict[str,float]=Field(default_factory=dict,max_length=12)
    previous_weights: dict[str,float]=Field(default_factory=dict,max_length=12)
    max_traded_fraction: float=Field(2,ge=0,le=4)
    one_way_cost_bp: float=Field(5,ge=0,le=100)
    holding_sessions: int=Field(21,ge=1,le=252)
    annual_cash_rate: float=Field(0.,ge=-.2,le=1.)
    robustness: float=Field(1,ge=0,le=5)
    prior_scale: float=Field(.05,gt=0,le=1)
    views: list[View]=Field(default_factory=list,max_length=24)


def covariance_estimate(r, mode, decay):
    centered=r-r.mean(axis=0)
    n,k=r.shape
    sample=centered.T@centered/(n-1)
    shrinkage=None
    if mode=="ewma":
        mass=decay**np.arange(n-1,-1,-1)
        mass/=mass.sum()
        demeaned=r-mass@r
        cov=(demeaned.T*mass)@demeaned/(1-mass@mass)
    elif mode=="one_factor":
        market=centered.mean(axis=1)
        if market@market<1e-16:
            raise ValueError("Equal-weight market has zero variance")
        beta=centered.T@market/(market@market)
        residual=centered-market[:,None]*beta
        cov=np.outer(beta,beta)*market.var(ddof=1)+np.diag(residual.var(axis=0,ddof=1))
    elif mode=="ledoit_wolf":
        mle=centered.T@centered/n
        target=np.eye(k)*np.trace(mle)/k
        # Sum of elementwise variances of observation outer products, scaled for the mean.
        delta=np.sum((mle-target)**2)
        noise=max(0.,(np.sum((centered**2).sum(axis=1)**2)/n-np.sum(mle**2))/n)
        shrinkage=float(np.clip(noise/delta,0,1)) if delta>0 else 0.
        cov=(1-shrinkage)*mle+shrinkage*target
    else:
        cov=sample
    if np.min(np.diag(cov))<=1e-14:
        raise ValueError("Covariance design requires positive marginal variances")
    return cov,shrinkage


def hierarchical_weights(cov):
    std=np.sqrt(np.diag(cov))
    corr=np.clip(cov/np.outer(std,std),-1,1)
    distance=np.sqrt(np.maximum(0,(1-corr)/2))
    np.fill_diagonal(distance,0)
    order=leaves_list(linkage(squareform(distance,checks=False),method="single"))
    w=np.ones(len(cov))
    blocks=[order]
    def cluster_variance(ids):
        block=cov[np.ix_(ids,ids)]
        iv=1/np.diag(block)
        iv/=iv.sum()
        return iv@block@iv
    while blocks:
        group=blocks.pop()
        if len(group)<2:
            continue
        left,right=np.array_split(group,[len(group)//2])
        a,b=cluster_variance(left),cluster_variance(right)
        weight=b/(a+b) if a+b>1e-15 else .5
        w[left]*=weight
        w[right]*=1-weight
        blocks.extend([left,right])
    return w


def posterior(cov,prior,views,assets,tau):
    if not views:
        return prior
    if any(not v.exposure or set(v.exposure)-set(assets) or not any(v.exposure.values()) for v in views):
        raise ValueError("Each view must specify nonzero exposures on selected assets")
    p=np.array([[v.exposure.get(a,0) for a in assets] for v in views])
    omega=np.diag([v.uncertainty**2 for v in views])
    q=np.array([v.annual_excess_return for v in views])
    prior_cov=tau*cov
    return prior+prior_cov@p.T@np.linalg.solve(p@prior_cov@p.T+omega,q-p@prior)


def portfolio_design(c,h,frame,cancel=lambda:False,progress=lambda *_:None):
    import cvxpy as cp
    assets=h["assets"]
    n=len(assets)
    if n<2 or len(frame)<=c.window:
        raise ValueError("Choose at least two assets and enough complete prices for the window")
    prices=frame[assets].to_numpy(float)[-c.window-1:]
    r=prices[1:]/prices[:-1]-1
    daily,shrink=covariance_estimate(r,c.covariance,c.ewma_decay)
    cov=daily*252
    eigen,vectors=np.linalg.eigh(cov)
    if np.min(eigen)<-1e-9:
        raise ValueError("Estimated covariance has a negative eigenvalue")
    root=np.sqrt(np.maximum(eigen,0))[:,None]*vectors.T
    def weights(mapping):
        if not mapping:
            return np.full(n,1/n)
        if set(mapping)!=set(assets) or abs(sum(mapping.values())-1)>1e-8:
            raise ValueError("Supply one weight per asset, summing to one")
        return np.array([mapping[a] for a in assets])
    equilibrium,previous=weights(c.equilibrium_weights),weights(c.previous_weights)
    if np.any(equilibrium<0):
        raise ValueError("Equilibrium weights must be nonnegative")
    prior=c.risk_aversion*cov@equilibrium
    bl=posterior(cov,prior,c.views,assets,c.prior_scale)
    groups=[]
    for g in c.group_limits:
        if len(set(g.assets))!=len(g.assets) or set(g.assets)-set(assets):
            raise ValueError("Each group must contain distinct selected assets")
        ids=[assets.index(a) for a in g.assets]
        groups.append((ids,g.gross_cap))
    def feasible(x,scale):
        common=[cp.sum(x)==scale,cp.norm1(x)<=c.gross_cap*scale,cp.abs(x)<=c.max_weight*scale,
                cp.norm1(x-scale*previous)<=c.max_traded_fraction*scale]
        if c.long_only:
            common.append(x>=0)
        return common+[cp.norm1(x[ids])<=cap*scale for ids,cap in groups]
    w=cp.Variable(n)
    trade=cp.norm1(w-previous)
    constraints=feasible(w,1.)
    penalty=c.one_way_cost_bp/10000*252/c.holding_sessions*trade
    variance=cp.sum_squares(root@w)
    returns=r.mean(axis=0)*252
    errors=np.sqrt(252/c.window)*cp.norm2(root@w)
    objectives={"minimum_variance":variance,"projected_hrp":cp.sum_squares(w-hierarchical_weights(cov)),
                "black_litterman":.5*c.risk_aversion*variance-bl@w+penalty,
                "robust_mean_variance":.5*c.risk_aversion*variance-returns@w+c.robustness*errors+penalty}
    rows=[]
    def record(name,x):
        traded=float(abs(x-previous).sum())
        viol=max(abs(x.sum()-1),abs(x).sum()-c.gross_cap,abs(x).max()-c.max_weight,
                 traded-c.max_traded_fraction,-x.min() if c.long_only else 0.,
                 *(abs(x[ids]).sum()-cap for ids,cap in groups))
        if viol>1e-6:
            raise ValueError("Optimizer returned infeasible exposure")
        vol=float(np.linalg.norm(root@x))
        rows.append(dict(policy=name,annual_volatility=vol,annual_sample_return=float(returns@x),
                         sample_sharpe=float((returns@x-c.annual_cash_rate)/vol) if vol>1e-12 else None,
                         traded_fraction=traded,one_way_cost_fraction=traded*c.one_way_cost_bp/10000,
                         weights=dict(zip(assets,x.tolist())),
                         component_volatility=dict(zip(assets,(x*(cov@x)/vol).tolist())) if vol>1e-12 else None))
        progress(len(rows),len(objectives)+1)
    for name,objective in objectives.items():
        if cancel():
            raise InterruptedError()
        prob=cp.Problem(cp.Minimize(objective),constraints)
        prob.solve(solver="CLARABEL")
        if prob.status!="optimal" or w.value is None:
            raise ValueError(f"{name} failed under the chosen constraints ({prob.status})")
        record(name,np.asarray(w.value))
    if cancel():
        raise InterruptedError()
    scaled=cp.Variable(n)
    scale=cp.Variable(nonneg=True)
    ratio=cp.Problem(cp.Maximize((returns-c.annual_cash_rate)@scaled),
                     [*feasible(scaled,scale),cp.norm2(root@scaled)<=1])
    ratio.solve(solver="CLARABEL")
    if ratio.status=="optimal" and ratio.value>1e-8 and scale.value>1e-10:
        record("maximum_sharpe",np.asarray(scaled.value)/float(scale.value))
    else:
        rows.append(dict(policy="maximum_sharpe",reason="No verified finite positive excess-return solution",
                         solver_status=ratio.status))
        progress(len(rows),len(objectives)+1)
    return dict(name=("SYNTHETIC · " if h["synthetic"] else "")+"Constrained portfolio designs",
                synthetic=h["synthetic"],currency=h["currency"],history_id=c.history_id,
                calibration=dict(first=frame.date.iloc[-c.window-1],last=frame.date.iloc[-1],observations=c.window,
                                 annual_covariance=cov.tolist(),shrinkage=shrink,assets=assets,annual_prior=prior.tolist(),
                                 annual_posterior=bl.tolist()),results={"Design":{"allocations":rows}},charts=[],
                limitations=["Fully invested one-currency estimates at calibration close. Previous and equilibrium weights default to equal. One-way traded fraction includes buys and sells. A group limit bounds gross exposure. BL and robust objectives charge amortized rebalance costs.",
                             "Risk contributions sum to predicted volatility. HRP is projected onto the feasible set. Ellipsoidal mean uncertainty assumes independent daily observations. Maximum sample Sharpe uses gross expected excess return over the configured annual cash rate. These estimates are hypothetical allocations."])
