"""Frozen entry rule with added neutrality. Retrospective rank instability only."""
import argparse
import hashlib
from itertools import combinations
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import rankdata
from run_spreads import ROOT, ECONOMIC_GROUPS, AccountConfig, simulate_account, targets_for
from run_regime import baseline
from qresearch.research_validation import block_mean_interval

RESULTS=Path(__file__).parent/'results'


def rank_instability(data):
    """Symmetric splits on already generated OOS paths, never refit on shuffled prices."""
    if data.shape[1]<2 or data.isna().any().any() or not data.index.is_monotonic_increasing:
        raise ValueError('Aligned chronological paths required')
    blocks=np.array_split(np.arange(len(data)),10)
    rows=[]
    for choice in combinations(range(10),5):
        ranks=[]
        for side in [True,False]:
            selected=np.concatenate([b for i,b in enumerate(blocks) if (i in choice)==side])
            panel=data.iloc[selected].to_numpy()
            sd=panel.std(axis=0,ddof=1)
            if (sd<=1e-12).any():
                raise ValueError('Undefined split Sharpe')
            ranks.append(rankdata(panel.mean(axis=0)/sd))
        winners=np.flatnonzero(ranks[0]==ranks[0].max())
        relative=ranks[1][winners]/(data.shape[1]+1)
        rows.append(dict(blocks=list(choice),winners=data.columns[winners].tolist(),
                         below_median=float(np.mean(relative<=.5))))
    return rows


def project(weights,train,assets,loading):
    returns=train[assets+['SPY']].pct_change().dropna().to_numpy()
    beta=np.cov(returns.T)[:-1,-1]/np.var(returns[:,-1],ddof=1)
    sectors=np.array([[float(a in group) for group in ECONOMIC_GROUPS.values()] for a in assets])
    x=np.column_stack([sectors,beta,loading])
    w=weights@(np.eye(len(assets))-x@np.linalg.pinv(x))
    gross=abs(w).sum(axis=1,keepdims=True)
    w=np.divide(w,gross,out=np.zeros_like(w),where=gross>1e-10)*.8
    w/=np.maximum(1,np.max(abs(w),axis=1,keepdims=True)/.15)
    if abs(w@x).max()>1e-8:
        raise ValueError('Neutrality failed')
    return w


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--prices',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    source=RESULTS/'spreads-v3'
    expected=json.loads((source/'protocol.json').read_text())['dataset_sha256']
    if hashlib.sha256(args.prices.read_bytes()).hexdigest()!=expected:
        raise ValueError('Wrong snapshot')
    panel=pd.read_csv(args.prices)
    panel=panel.loc[panel.date.between('2019-01-03','2025-12-31')].reset_index(drop=True)
    assets=sum(ECONOMIC_GROUPS.values(),[])
    out=args.output
    out.mkdir(exist_ok=False,parents=True)
    protocol=dict(dataset_sha256=expected,entry_source=hashlib.sha256((source/'screens.json').read_bytes()).hexdigest(),
        status='Exploratory post-study ablation. No new entry tuning.',
        hypothesis='Remove peer group, SPY beta and PC1 exposures at decision time. Cap each name at 15%.',
        costs=[0,2,5,10,20],dates=['2021-01-04','2025-12-31'],seed=1729,
        pbo='Ten contiguous blocks of fixed 252-day portfolio-policy paths at 5 bp, all 252 symmetric splits. Rank diagnostic only.')
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2))
    screens=json.loads((source/'screens.json').read_text())
    daily=[];trials=[]
    for item in screens:
        if item['family']!='pca_residual':
            continue
        fold=item['fold']
        start=504+fold*126
        stop=min(start+125,len(panel)-1)
        if panel.date.iloc[start-1]!=item['formation_last']:
            raise ValueError('Unmatched fold')
        target,screen=targets_for(panel,start-504,start-1,stop,'pca_residual',item['selected_entry'],assets)
        fit=screen[0]['fit']
        loading=np.array(fit['scale'])[:,None]*np.array(fit['loadings'])
        target[:,0]=project(target[:,0],panel.iloc[start-504:start],assets,loading)
        for cost in protocol['costs']:
            cfg=AccountConfig(commission_bps=.4*cost,slippage_bps=.6*cost)
            account=simulate_account(panel[assets].to_numpy()[:stop+1],panel.date.tolist()[:stop+1],target,
                ['neutral'],assets,cfg,start=start-1,liquidate=True)
            trials.append(dict(fold=fold,cost_bps=cost,entry=item['selected_entry'],**account['metrics']))
            daily.append(baseline.ledger(account,fold,.6*cost).reset_index().assign(cost_bps=cost))
    frame=pd.concat(daily)
    frame.to_csv(out/'daily.csv',index=False)
    control=pd.read_csv(source/'daily.csv').query("family=='pca_residual'")
    metrics=[]
    for cost,g in frame.groupby('cost_bps'):
        ref=control[control.cost_bps==cost]
        if not np.array_equal(g.date,ref.date):
            raise ValueError('Mismatched dates')
        metrics.append(dict(cost_bps=int(cost),**baseline.statistics(g.net_return.to_numpy()),
            annual_turnover=float(g.turnover.mean()*252),
            paired=block_mean_interval(g.net_return.to_numpy()-ref.net_return.to_numpy())))
    panel=pd.read_csv(RESULTS/'portfolio-v1/daily.csv').query('cost_bps==5 and window==252')
    ranks=rank_instability(panel.pivot(index='date',columns='policy',values='net_return'))
    summary=dict(metrics=metrics,pbo_diagnostic=float(np.mean([r['below_median'] for r in ranks])))
    (out/'trials.json').write_text(json.dumps(trials+ranks,indent=2,allow_nan=False))
    (out/'results.json').write_text(json.dumps(summary,indent=2,allow_nan=False))
    print(summary['pbo_diagnostic'],metrics[2])


if __name__=='__main__':
    main()
