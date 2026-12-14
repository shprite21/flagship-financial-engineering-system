"""Causal sleeve controls on the frozen panel. No optimization on evaluation outcomes."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.covariance import LedoitWolf
from threadpoolctl import threadpool_limits

from run_regime import ROOT, baseline, RegimeConfig, regimes
from qresearch.regimes import MomentumStrategy, MeanReversionStrategy, spread_targets, BUDGETS
from qresearch.equity_account import simulate_account
from qresearch.spread_discovery import ECONOMIC_GROUPS


def normalize(x):
    gross = np.abs(x).sum(axis=1, keepdims=True)
    return np.divide(x, gross, out=np.zeros_like(x, dtype=float), where=gross > 1e-10)


def optimize(sleeves, history, prior, cost=.0005):
    """Long-only sleeve budgets with cash. Full covariance penalizes correlated exposures."""
    cov = LedoitWolf().fit(history).covariance_
    mu = history.mean(axis=0) * .25
    def objective(b):
        w = b @ sleeves
        return 1e4 * (3*w@cov@w - mu@w + cost/21*np.abs(w-prior).sum()
                      + .00005*np.sum((w-prior)**2))
    def limits(b):
        weights = b @ sleeves
        return np.r_[.8-b.sum(), .25-np.abs(weights), .45-abs(weights.sum())]
    fit = minimize(objective, np.zeros(len(sleeves)), method='SLSQP',
                   bounds=[(0,.35)]*len(sleeves), constraints={'type':'ineq','fun':limits},
                   options={'maxiter':500,'ftol':1e-9})
    if not fit.success or limits(fit.x).min() < -1e-7:
        raise ValueError(fit.message)
    return fit.x @ sleeves, fit.x


def controls(panel, assets, result, start):
    prices = panel[assets].astype(float)
    n, k = prices.shape
    r = prices.pct_change()
    mom = MomentumStrategy(short_window=20,long_window=60).generate_positions(prices).positions.to_numpy()/k
    mr = normalize(MeanReversionStrategy(window=20,entry_threshold=1.5,exit_threshold=.5)
                   .generate_positions(prices).positions.to_numpy())
    arb = np.zeros_like(mom)
    for j, fit in enumerate(result['fits']):
        begin = start+126*j
        end = min(n-1,begin+125)
        estimate = fit['cointegration']
        if estimate['eligible']:
            seg,_ = spread_targets(prices.to_numpy()[:end+1],assets,estimate['weights'],begin,end,exposure=1.)
            arb[begin:end+1] = seg[begin:,0]
    ranks = prices.pct_change(126).rank(axis=1,pct=False)-(k+1)/2
    prior = prices.shift(1).rolling(55)
    breakout = (prices>prior.max()).astype(float)-(prices<prior.min()).astype(float)
    vol = r.rolling(63).std()
    defensive = (k+1)/2-vol.rank(axis=1)
    sectors = pd.DataFrame({s:panel[names].pct_change(63).mean(axis=1)
                            for s,names in ECONOMIC_GROUPS.items()})
    ranked = sectors.rank(axis=1)-(len(sectors.columns)+1)/2
    rotation = np.column_stack([ranked[next(s for s,names in ECONOMIC_GROUPS.items() if a in names)] for a in assets])
    raw = dict(time_series=mom, reversion=mr, statistical_arbitrage=arb,
               cross_section=normalize(ranks.to_numpy()), breakout=normalize(breakout.to_numpy()),
               low_volatility=normalize(defensive.to_numpy()), sector_rotation=normalize(rotation))
    targets = {name:.8*w[:,None,:] for name,w in raw.items()}
    market = r.mean(axis=1)
    equal = np.full((n,1,k),.8/k)
    targets['trend_gate'] = equal*(market.rolling(126).sum()>0).to_numpy()[:,None,None]
    targets['volatility_gate'] = equal*(market.rolling(20).std()<market.rolling(252).std()).to_numpy()[:,None,None]
    state = pd.DataFrame(result['results']['HMM allocation']['regimes'])
    labels = list(BUDGETS)
    p = state[labels].to_numpy()
    state['entropy'] = -(p*np.log(np.maximum(p,1e-300))).sum(axis=1)/np.log(3)
    active = int(p[0].argmax())
    sticky = []
    for row in p:
        if row.max()-row[active] > .25:
            active = int(row.argmax())
        sticky.append(labels[active])
    state['sticky'] = sticky
    base = np.stack([mom,mr,arb],axis=1)
    budgets = p @ np.stack(list(BUDGETS.values()))
    controls = dict(hmm=budgets, static=np.ones_like(budgets)/3,
                    hysteresis=np.stack([BUDGETS[label] for label in sticky]))
    fits = []
    for name,b in controls.items():
        w = np.zeros_like(base)
        w[start:] = .8*base[start:]*b[:,:,None]
        targets[name] = w
        targeted = w.copy()
        for i in range(start,n-1,21):
            history = r.iloc[i-125:i+1].to_numpy()
            sd = (history @ w[i].sum(axis=0)).std(ddof=1)*np.sqrt(252)
            targeted[i] *= min(1/max(np.abs(w[i]).sum()/.8,1e-9), .05/max(sd,1e-9))
        targets[name+'_vol5'] = targeted
    blended = np.zeros_like(equal)
    current = np.zeros(k)
    for i in range(start,n-1,21):
        try:
            current,b = optimize(np.stack([v[i] for v in raw.values()]),r.iloc[i-125:i+1].to_numpy(),current)
            fits.append(dict(date=panel.date.iloc[i],weights=current.tolist(),budgets=b.tolist(),status='completed'))
        except ValueError as e:
            fits.append(dict(date=panel.date.iloc[i],reason=str(e),status='failed'))
        blended[i,0] = current
    targets['regularized'] = blended
    return targets,state,fits


@threadpool_limits.wrap(limits=1)
def main():
    parser = argparse.ArgumentParser()
    for key in ('prices','manifest','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    args = parser.parse_args()
    original = json.loads((ROOT/'research/validation/protocol.json').read_text())
    panel,_ = baseline.load_snapshot(args.prices,args.manifest,original)
    full = pd.read_csv(args.prices).set_index('date').loc[panel.date].reset_index()
    assets = original['regime']['assets']
    cfg = RegimeConfig(initial_train=504,refit_every=126,iterations=200,seed=42,rebalance_every=21)
    start = cfg.initial_train-1
    out = args.output
    out.mkdir(exist_ok=False,parents=True)
    protocol = dict(dataset_sha256=original['snapshot_sha256'],assets=assets,config=cfg.model_dump(),
        status='Exploratory, inspected survivor universe. Sector proxies use equal-weight peer returns.',
        hypothesis='Control for volatility and turnover and isolate each sleeve before blending',
        costs=[0,2,5,10,20],dates=full.date.iloc[[start+1,-1]].tolist(),
        constraints='No dated ADV or borrow. Research only. Optimizer limits each name (one per sector) to 25%, net to 45% and gross to 80%.')
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2))
    result = regimes(cfg,dict(assets=assets,synthetic=False,currency='USD'),full)
    targets,state,fits = controls(full,assets,result,start)
    state.to_csv(out/'states.csv',index=False)
    (out/'fits.json').write_text(json.dumps(fits+result['fits'],indent=2,allow_nan=False))
    targets['spy'] = np.full((len(full),1,1),.98)
    rows, ledgers = [], []
    for name,w in targets.items():
        names = ['SPY'] if name=='spy' else assets
        mask = np.zeros(len(full),bool)
        mask[start::len(full) if name=='spy' else 21] = True
        for cost in protocol['costs']:
            config = cfg.model_copy(update=dict(commission_bps=.4*cost,slippage_bps=.6*cost))
            account = simulate_account(full[names].to_numpy(),full.date.tolist(),w,
                [name+str(i) for i in range(w.shape[1])],names,config,start,decision_mask=mask)
            daily = baseline.ledger(account,0,.6*cost)
            rows.append(dict(policy=name,cost_bps=cost,**baseline.statistics(daily.net_return.to_numpy()),
                             annual_turnover=float(daily.turnover.mean()*252),rejected=account['metrics']['rejected_rebalances']))
            ledgers.append(daily.reset_index().assign(policy=name,cost_bps=cost))
    pd.concat(ledgers).to_csv(out/'daily.csv',index=False)
    (out/'results.json').write_text(json.dumps(rows,indent=2,allow_nan=False))
    print(pd.DataFrame(rows).query('cost_bps==5').to_string(index=False))


if __name__=='__main__':
    main()
