"""Formation-only economic spread screening; execution eligibility fails closed."""
from itertools import combinations
import numpy as np
from .cointegration import estimate, residual_stationarity
from .research_validation import by_adjust

# Predeclared economic groups from the available universe, never performance-ranked.
ECONOMIC_GROUPS = {'banks':['BAC','C','JPM','WFC'], 'energy':['COP','CVX','SLB','XOM'],
    'health':['ABT','JNJ','MRK','PFE'], 'staples':['CL','KO','PEP','PG'],
    'technology':['AAPL','IBM','MSFT','ORCL'], 'retail':['COST','HD','TGT','WMT']}


def ou_diagnostics(spread):
    x=np.asarray(spread,float)
    if x.ndim!=1 or len(x)<80 or not np.isfinite(x).all() or x.std()<1e-10:
        raise ValueError('Nondegenerate finite formation spread required')
    design=np.column_stack([np.ones(len(x)-1),x[:-1]])
    intercept,phi=np.linalg.lstsq(design,x[1:],rcond=None)[0]
    half_life=float(-np.log(2)/np.log(phi)) if 0<phi<1 else None
    lags=np.arange(2,min(21,len(x)//4))
    scales=np.array([np.std(x[lag:]-x[:-lag],ddof=1) for lag in lags])
    hurst=float(np.polyfit(np.log(lags),np.log(scales),1)[0]) if (scales>0).all() else None
    split=len(x)//2
    variance_ratio=float(np.var(x[split:],ddof=1)/max(np.var(x[:split],ddof=1),1e-16))
    mean_shift=float(abs(x[split:].mean()-x[:split].mean())/x.std(ddof=1))
    return dict(ar1_phi=float(phi),ou_level=float(intercept/(1-phi)) if abs(phi-1)>1e-8 else None,
                half_life=half_life,hurst_supplementary=hurst,
                half_sample_variance_ratio=variance_ratio,half_sample_mean_shift_sd=mean_shift,
                stable=bool(half_life is not None and 2<=half_life<=60 and .25<=variance_ratio<=4 and mean_shift<=1))


def execution_eligibility(assets,as_of,records,*,notional=None,participation=.01,max_cost_bps=None,max_borrow=None):
    """Use only records explicitly available by formation date, effective then.

    Required records include historical borrow and estimated cost/liquidity.
    Current metadata cannot be backfilled into historical decisions.
    """
    if not 0 < participation <= 1:
        raise ValueError('Invalid participation limit')
    reasons=[]
    for asset in assets:
        eligible=[r for r in records if r['asset']==asset and r['available_at']<=as_of
                  and r['effective_from']<=as_of and (not r.get('effective_to') or as_of<r['effective_to'])]
        if not eligible:
            reasons.append(asset+': missing dated execution metadata'); continue
        record=max(eligible,key=lambda r:r['available_at'])
        if notional is not None:
            size=notional.get(asset)
            adv=record.get('dollar_adv')
            if (not isinstance(size,(float,int)) or not np.isfinite(size) or
                    not isinstance(adv,(float,int)) or abs(size)>participation*adv):
                reasons.append(asset+': unavailable size or participation limit exceeded')
        for field,limit in [('one_way_cost_bps',max_cost_bps),('annual_borrow_rate',max_borrow)]:
            if limit is not None and isinstance(record.get(field),(float,int)) and record[field]>limit:
                reasons.append(asset+': '+field+' exceeds budget')
        if record.get('borrow_available') is not True:
            reasons.append(asset+': borrow unavailable')
        for key in ['dollar_adv','one_way_cost_bps','annual_borrow_rate']:
            value=record.get(key)
            if not isinstance(value,(int,float)) or not np.isfinite(value) or value<0 or (key=='dollar_adv' and value==0):
                reasons.append(asset+': invalid '+key)
    return dict(eligible=not reasons,reasons=reasons)


def discover(frame,as_of,records=(),groups=None):
    """Call with a dated DataFrame. All statistics exclude rows after as_of."""
    formation=frame.loc[:as_of]
    groups=ECONOMIC_GROUPS if groups is None else groups
    rows=[]
    for sector,names in groups.items():
        for assets in combinations([a for a in names if a in formation.columns],2):
            prices=formation[list(assets)].to_numpy(float)
            try:
                fit=estimate(prices,'eg')
                diagnostics=ou_diagnostics(np.log(prices)@fit['weights']) if fit['weights'] else {}
                adf=residual_stationarity(prices,fit['weights']) if fit['weights'] else None
                row=dict(sector=sector,assets=list(assets),fit=fit,diagnostics=diagnostics,
                         residual_adf_diagnostic=adf,p_value=fit.get('p_value') if fit.get('p_value') is not None else 1.)
            except (ValueError,np.linalg.LinAlgError) as exc:
                row=dict(sector=sector,assets=list(assets),p_value=1.,error=str(exc),diagnostics={})
            row['execution']=execution_eligibility(assets,as_of,records)
            rows.append(row)
    adjusted=by_adjust([r['p_value'] for r in rows])
    for row,q in zip(rows,adjusted):
        row['dependent_fdr_q']=float(q)
        row['statistically_eligible']=bool(q<=.05 and row['diagnostics'].get('stable',False))
        row['executable_eligible']=row['statistically_eligible'] and row['execution']['eligible']
    return rows


def causal_hedges(log_prices,window=126,method='rolling',process_variance=1e-6,measurement_variance=1e-4):
    """One-step residuals use coefficients before observing the current response."""
    data=np.asarray(log_prices,float)
    if data.ndim!=2 or data.shape[1]!=2 or not np.isfinite(data).all() or window<20:
        raise ValueError('Two finite log-price series and window >=20 required')
    if method not in {'rolling','kalman'} or process_variance<0 or measurement_variance<=0:
        raise ValueError('Invalid hedge estimator')
    out=[]; beta=None; covariance=np.eye(2)
    for i in range(window,len(data)):
        if method=='rolling' or beta is None:
            beta=np.linalg.lstsq(np.column_stack([np.ones(window),data[i-window:i,1]]),data[i-window:i,0],rcond=None)[0]
        x=np.array([1.,data[i,1]])
        residual=float(data[i,0]-x@beta)
        out.append(dict(index=i,intercept=float(beta[0]),hedge_ratio=float(beta[1]),residual=residual))
        if method=='kalman':
            prior=covariance+np.eye(2)*process_variance
            gain=prior@x/(measurement_variance+x@prior@x)
            beta=beta+gain*residual
            # Joseph form preserves PSD under rounding.
            a=np.eye(2)-np.outer(gain,x)
            covariance=a@prior@a.T+measurement_variance*np.outer(gain,gain)
    return out


def pca_residuals(formation_returns,evaluation_returns,components=1):
    """Separate factor-residual family; no claim of cointegration."""
    train=np.asarray(formation_returns,float); evaluation=np.asarray(evaluation_returns,float)
    if train.ndim!=2 or evaluation.ndim!=2 or train.shape[1]!=evaluation.shape[1] or not 1<=components<train.shape[1]:
        raise ValueError('Compatible panels and fewer components than assets required')
    mean=train.mean(axis=0); scale=train.std(axis=0,ddof=1)
    if not np.isfinite(train).all() or not np.isfinite(evaluation).all() or (scale<=1e-12).any():
        raise ValueError('Finite nonconstant factor panels required')
    _,_,vectors=np.linalg.svd((train-mean)/scale,full_matrices=False)
    loadings=vectors[:components].T
    x=(evaluation-mean)/scale
    return (x-x@loadings@loadings.T)*scale,dict(mean=mean.tolist(),scale=scale.tolist(),loadings=loadings.tolist())
