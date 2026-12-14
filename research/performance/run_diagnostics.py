"""Post-study diagnostics. These estimates must never feed selection or refitting."""
import argparse
import json
import hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from run_regime import ROOT, baseline
from qresearch.research_validation import block_mean_interval, hac_mean, by_adjust
from qresearch.equity_account import performance, simulate_account, AccountConfig
from qresearch.portfolio_research import allocate
from qresearch.spread_discovery import ECONOMIC_GROUPS

RESULTS=Path(__file__).parent/'results'


def read(name):
    return json.loads((RESULTS/name).read_text())


def risk_adjusted(g, factors, ref):
    y=g.set_index('date').net_return
    if not y.index.equals(ref.index) or y.index.has_duplicates:
        raise ValueError('Unpaired dates')
    x=factors.loc[y.index].to_numpy()
    b=np.linalg.lstsq(np.column_stack([np.ones(len(x)),x]),y,rcond=None)[0]
    hac=hac_mean(y-ref)
    var=float(y.var())
    se=hac_mean(y)['standard_error']
    return dict(**performance(1e5*np.r_[1,(1+y).cumprod()]),
        annual_daily_mean_intercept=float(252*b[0]), exposures=dict(zip(factors.columns,b[1:].tolist())),
        volatility=float(y.std()*np.sqrt(252)),effective_sessions_hac=min(len(y),var/se**2) if se else None,
        annual_returns={str(k):float((1+v).prod()-1) for k,v in y.groupby(y.index.str[:4])},
        paired_vs_control=hac,paired_interval=block_mean_interval(y-ref))


def crossings(cost, growth):
    pairs=[]
    for i in range(1,len(cost)):
        a,b=growth[i-1:i+1]
        if a*b<=0 and a!=b:
            pairs.append(float(cost[i-1]-a*(cost[i]-cost[i-1])/(b-a)))
    return pairs


def screens(panel):
    records=[]
    for trial in read('spreads-v3/trials.json'):
        if trial['entry']!=1.5 or trial['family'] not in ('dynamic_pairs','johansen_baskets'):
            continue
        train=panel.loc[trial['formation_first']:trial['formation_last']]
        for item in trial['screen']:
            rec=dict(fold=trial['fold'],family=trial['family'],assets=item['assets'],
                eligible=item.get('statistically_eligible',item['fit']['eligible']),
                raw=item['fit']['eligible'],adjusted=item.get('dependent_fdr_q'))
            if trial['family']=='dynamic_pairs':
                residual=np.log(train[item['assets']].to_numpy())@item['fit']['weights']
                # Descriptive maximum standardized cumulative deviation, no IID critical values.
                cusum=np.cumsum(residual-residual.mean())/(np.sqrt(len(train))*residual.std(ddof=1))
                rec.update(cusum=float(abs(cusum).max()),stable=item['diagnostics']['stable'],
                           break_candidate=train.index[abs(cusum).argmax()])
            records.append(rec)
    return records


def spread_activity(out):
    prefix=RESULTS/'spreads-v3'
    positions=pd.read_csv(prefix/'positions.csv')
    trades=pd.read_csv(prefix/'trades.csv')
    info=[]
    for (family,cost),g in positions.groupby(['family','cost_bps']):
        t=trades[(trades.family==family)&(trades.cost_bps==cost)&trades.accepted]
        episodes=[];turn=0.
        for fold,a in g.groupby('fold'):
            live=(a.gross_exposure>0).to_numpy()
            if live[0] or live[-1]:
                raise ValueError('Incomplete exposure episode')
            starts=np.flatnonzero(np.diff(live.astype(int))==1)
            ends=np.flatnonzero(np.diff(live.astype(int))==-1)
            nav=a.equity.to_numpy()
            for s,e in zip(starts,ends):
                episodes.append(dict(fold=int(fold),sessions=int(e-s),net=float(nav[e+1]-nav[s])))
            f=t[t.fold==fold]
            mid=f.price/(1+np.sign(f.quantity)*.6*cost/10000)
            prev=a.set_index('date').equity.shift().loc[f.date].to_numpy()
            turn+=float((abs(f.quantity)*mid/prev).sum())
        n=len(episodes)
        info.append(dict(family=family,cost_bps=int(cost),legs=len(t),episodes=n,
            annual_turnover=turn*252/(len(g)-g.fold.nunique()),
            mean_holding=float(np.mean([e['sessions'] for e in episodes])) if n else None,
            mean_net_per_episode=float(np.mean([e['net'] for e in episodes])) if n else None,
            episode_detail=episodes))
    (out/'activity.json').write_text(json.dumps(info,indent=2))


def robustness(panel,assets,out):
    records=[]
    for universe,names in [('original',assets),('alternate',['PEP','CVX','BAC','IBM','MRK','COST'])]:
        prices=panel[names].to_numpy()
        dates=panel.index.tolist()
        start=dates.index('2020-12-31')
        r=prices[1:]/prices[:-1]-1
        for policy in ['equal','minimum_variance','mean_variance']:
            for cov in (['sample'] if policy=='equal' else ['sample','ledoit_wolf','ewma']):
                target=np.zeros((len(panel),1,6))
                mask=np.zeros(len(panel),bool)
                previous=np.ones(6)/6
                last=start
                for i in range(start,len(panel)-1,21):
                    drift=previous*prices[i]/prices[last]
                    try:
                        w,d=allocate(r[i-252:i],policy,drift/drift.sum(),window_covariance=cov)
                    except ValueError as exc:
                        records.append(dict(universe=universe,policy=policy,mode=cov,date=dates[i],status='failed',error=str(exc)))
                        continue
                    target[i,0]=.9*w
                    mask[i]=True
                    previous=w;last=i
                    future=r[i+1:i+22]
                    records.append(dict(universe=universe,policy=policy,mode=cov,date=dates[i],status='completed',
                        weights=w.tolist(),mean_error=float((r[i-252:i].mean(axis=0)-future.mean(axis=0))@w),
                        covariance_frobenius_error=float(np.linalg.norm(np.array(d['covariance'])-np.cov(future.T))),
                        weight_hhi=float(w@w)))
                account=simulate_account(prices,dates,target,[policy],names,AccountConfig(),start,decision_mask=mask)
                yield dict(universe=universe,assets=names,policy=policy,mode=cov,**account['metrics'])
    (out/'trials.json').write_text(json.dumps(records,indent=2,allow_nan=False))


@threadpool_limits.wrap(limits=1)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--prices',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    original=json.loads((ROOT/'research/validation/protocol.json').read_text())
    if hashlib.sha256(args.prices.read_bytes()).hexdigest()!=original['snapshot_sha256']:
        raise ValueError('Snapshot mismatch')
    panel=pd.read_csv(args.prices,index_col='date')
    assets=original['regime']['assets']
    out=args.output
    out.mkdir(exist_ok=False,parents=True)
    protocol=dict(status='Exploratory post-study attribution, no tuning',dataset_sha256=original['snapshot_sha256'],
        factors='SPY plus six peer equal-weight returns less SPY. Descriptive contemporaneous regression.',
        reference='Daily original HMM, 21-session static, equal by window, or flat KO/PEP',
        inference='20-session HAC and circular block intervals. BY on all nondegenerate paired tests.',
        robustness='Two six-stock panels, 252 sessions, every 21 sessions, 5 bp. Alternate is another survivor sample.',
        seeds=[1729],dates=['2021-01-04','2025-12-31'])
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2))
    r=panel.pct_change()
    factors=r[['SPY']].copy()
    for group,names in ECONOMIC_GROUPS.items():
        factors[group]=r[names].mean(axis=1)-r.SPY
    rows=[];break_even=[]
    for folder,cols,control in [('regime-v1',['arm','specification'],'original'),('controls-v1',['policy'],'static'),
            ('portfolio-v1',['window','policy'],'equal'),('spreads-v3',['family'],'fixed_ko_pep')]:
        frame=pd.read_csv(RESULTS/folder/'daily.csv')
        for key,g in frame.groupby(cols):
            curve=g.groupby('cost_bps').net_return.apply(lambda x:(1+x).prod()**(252/len(x))-1)
            cuts=crossings(curve.index.to_numpy(),curve.to_numpy())
            meta=dict(source=folder,name='/'.join(map(str,key)))
            break_even.append(dict(**meta,costs=curve.index.tolist(),cagr=curve.tolist(),crossings_bps=cuts))
            sample=g[g.cost_bps==5]
            ref=frame[(frame.cost_bps==5)&(frame[cols[-1]]==control)]
            if len(cols)>1:
                ref=ref[ref[cols[0]]==key[0]]
            if meta['name']=='hmm_vol5':
                ref=frame[(frame.cost_bps==5)&(frame.policy=='static_vol5')]
            rows.append(dict(**meta,reference=str(ref[cols[-1]].iloc[0]),**risk_adjusted(sample,factors,ref.set_index('date').net_return)))
    valid=[row for row in rows if row['paired_vs_control']['two_sided_p'] is not None]
    for row,q in zip(valid,by_adjust([row['paired_vs_control']['two_sided_p'] for row in valid])):
        row['by_q']=float(q)
    weights=[]
    for (window,policy),g in pd.DataFrame(read('portfolio-v1/fits.json')).groupby(['window','policy']):
        w=np.array(g.loc[g.status=='completed','weights'].tolist())
        weights.append(dict(window=int(window),policy=policy,failed=int((g.status!='completed').sum()),
             mean_hhi=float(np.mean((w*w).sum(axis=1))),mean_l1_change=float(abs(np.diff(w,axis=0)).sum(axis=1).mean())))
    spread_activity(out)
    results=dict(attribution=rows,break_even=break_even,weight_stability=weights,
                 screens=screens(panel),robustness=list(robustness(panel,assets,out)))
    (out/'results.json').write_text(json.dumps(results,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
