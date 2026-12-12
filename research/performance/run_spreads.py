"""Nested, price-only exploratory spread families; production eligibility separate."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
from qresearch.spread_discovery import discover, ECONOMIC_GROUPS, causal_hedges, pca_residuals
from qresearch.cointegration import estimate, spread_targets
from qresearch.equity_account import AccountConfig,simulate_account

FAMILIES=['fixed_ko_pep','dynamic_pairs','johansen_baskets','kalman_pairs','pca_residual']


def targets_for(frame,formation_start,decision_start,stop,family,entry,assets):
    prices=frame[assets].to_numpy(float)
    train=frame.iloc[formation_start:decision_start+1]
    output=np.zeros((stop+1,1,len(assets)))
    selected=[];screen=[]
    if family=='pca_residual':
        train_returns=np.diff(np.log(train[assets].to_numpy(float)),axis=0)
        all_returns=np.diff(np.log(prices[:stop+1]),axis=0)
        residual,fit=pca_residuals(train_returns,all_returns,components=1)
        # Projection removes market-dollar and frozen first-PC exposure.
        loading=np.array(fit['loadings'])*np.array(fit['scale'])[:,None]
        nuisance=np.column_stack([np.ones(len(assets)),loading])
        projection=np.eye(len(assets))-nuisance@np.linalg.pinv(nuisance)
        for i in range(decision_start,stop+1):
            trailing=residual[max(0,i-20):i]
            scale=trailing.std(axis=0,ddof=1)*np.sqrt(len(trailing))
            z=np.divide(trailing.sum(axis=0),scale,out=np.zeros(len(assets)),where=scale>1e-12)
            raw=projection@np.where(abs(z)>entry,-z,0)
            gross=abs(raw).sum()
            if gross>0:output[i,0]=raw/gross*.8
        return output,[dict(family=family,fit=fit,status='separate exploratory residual-return strategy')]
    if family=='fixed_ko_pep':
        fit=estimate(train[['KO','PEP']].to_numpy(),'eg')
        if fit['eligible']:selected.append((['KO','PEP'],fit['weights']))
        screen=[dict(assets=['KO','PEP'],fit=fit)]
    elif family=='johansen_baskets':
        for names in ECONOMIC_GROUPS.values():
            names=[a for a in names if a in assets]
            fit=estimate(train[names].to_numpy(),'johansen')
            screen.append(dict(assets=names,fit=fit,status='nominal trace gate; exploratory multiple baskets'))
            if fit['eligible']:selected.append((names,fit['weights']))
    else:
        dated=train[assets].copy();dated.index=train.date
        screen=discover(dated,str(train.date.iloc[-1]))
        accepted=[r for r in screen if r['statistically_eligible']]
        # Limit one spread per economic group; ranking only formation evidence.
        sectors=set()
        for row in sorted(accepted,key=lambda r:r['dependent_fdr_q']):
            if row['sector'] not in sectors:
                selected.append((row['assets'],row['fit']['weights']));sectors.add(row['sector'])
    for names,weights in selected:
        local=prices[:stop+1,[assets.index(a) for a in names]]
        spread=np.log(train[names].to_numpy())@weights
        scale=float(np.std(np.diff(spread),ddof=1)*np.sqrt(252))
        exposure=min(.8/max(len(selected),1),.10/max(scale,1e-8)/max(len(selected),1),.25)
        # Reject entries whose formation dispersion cannot cover round-trip 5bp legs.
        if entry*np.std(spread,ddof=1)<=.001:continue
        if family=='kalman_pairs':
            hedges=causal_hedges(np.log(local),window=min(126,decision_start),method='kalman')
            residual=[];signal=0
            for row in hedges:
                residual.append(row['residual']);i=row['index']
                if i<decision_start or len(residual)<21:continue
                past=np.array(residual[-21:-1]);sd=past.std(ddof=1)
                z=(row['residual']-past.mean())/sd if sd>1e-10 else 0
                if abs(z)>.5 and signal==0 and abs(z)>=entry:signal=-np.sign(z)
                elif abs(z)<=.5:signal=0
                w=np.array([1.,-row['hedge_ratio']]);w/=abs(w).sum()
                output[i,0,[assets.index(a) for a in names]]+=signal*w*exposure
        else:
            target,_=spread_targets(local,names,weights,decision_start,stop,lookback=20,entry=entry,exit=.5,exposure=exposure)
            output[:,0,[assets.index(a) for a in names]]+=target[:,0,:]
    return output,screen


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prices',required=True,type=Path);parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    expected=json.loads((ROOT/'research/validation/protocol.json').read_text())['snapshot_sha256']
    if hashlib.sha256(args.prices.read_bytes()).hexdigest()!=expected:raise ValueError('Wrong snapshot')
    frame=pd.read_csv(args.prices);frame=frame[(frame.date>='2019-01-03')&(frame.date<='2025-12-31')].reset_index(drop=True)
    assets=[a for names in ECONOMIC_GROUPS.values() for a in names]
    protocol=dict(families=FAMILIES,formation=378,validation=126,test=126,entry_grid=[1.5,2.,2.5],
        status='exploratory price-only comparison; historical borrow and liquidity unavailable',
        production_eligibility='blocked by absent point-in-time execution metadata',
        costs=[0,2,5,10,20],borrow_rate=.03,dataset_sha256=expected,
        selection='Inner validation net Sharpe, then refit discovery using only full formation data; undefined scores cannot win',
        no_claim='No basket-wide multiplicity correction or executable short universe established')
    (args.output/'protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    trials=[];screens=[];results=[];daily=[];trades=[];positions=[]
    for fold,start in enumerate(range(504,len(frame),126)):
        stop=min(start+126,len(frame))-1;lo=start-504;split=start-126
        for family in FAMILIES:
            best=None;best_score=-np.inf
            entries=[2.] if family=='fixed_ko_pep' else protocol['entry_grid']
            for entry in entries:
                target,screen=targets_for(frame,lo,split-1,start-1,family,entry,assets)
                account=simulate_account(frame[assets].to_numpy()[:start],frame.date.tolist()[:start],target,[family],assets,AccountConfig(),start=split-1,liquidate=True)
                score=account['metrics']['sharpe']
                trials.append(dict(fold=fold,family=family,entry=entry,status='completed',metrics=account['metrics'],
                    formation_first=frame.date.iloc[lo],formation_last=frame.date.iloc[split-1],
                    validation_first=frame.date.iloc[split],validation_last=frame.date.iloc[start-1],screen=screen))
                if score is not None and score>best_score:best=entry;best_score=score
            # Fixed baseline remains the prespecified rule regardless of validation score.
            if family=='fixed_ko_pep':best=2.
            if best is None:
                target=np.zeros((stop+1,1,len(assets)));screen=[]
            else:target,screen=targets_for(frame,lo,start-1,stop,family,best,assets)
            screens.append(dict(fold=fold,family=family,selected_entry=best,formation_last=frame.date.iloc[start-1],screen=screen))
            for cost in protocol['costs']:
                cfg=AccountConfig(commission_bps=.4*cost,slippage_bps=.6*cost)
                account=simulate_account(frame[assets].to_numpy()[:stop+1],frame.date.tolist()[:stop+1],target,[family],assets,cfg,start=start-1,liquidate=True)
                results.append(dict(fold=fold,family=family,cost_bps=cost,selected_entry=best,**account['metrics']))
                trades.extend(dict(fold=fold,family=family,cost_bps=cost,**t) for t in account['trades'])
                positions.extend(dict(fold=fold,family=family,cost_bps=cost,date=r['date'],equity=r['equity'],
                    gross_exposure=r['gross_exposure'],**r['positions']) for r in account['equity'])
                nav=[r['equity'] for r in account['equity']]
                daily.extend(dict(date=account['equity'][i]['date'],fold=fold,family=family,cost_bps=cost,net_return=nav[i]/nav[i-1]-1) for i in range(1,len(nav)))
        print(f'Completed fold {fold}',flush=True)
    for name,content in [('trials',trials),('screens',screens),('results',results)]:
        (args.output/(name+'.json')).write_text(json.dumps(content,indent=2,allow_nan=False)+'\n')
    pd.DataFrame(daily).to_csv(args.output/'daily.csv',index=False)
    pd.DataFrame(trades).to_csv(args.output/'trades.csv',index=False)
    pd.DataFrame(positions).to_csv(args.output/'positions.csv',index=False)


if __name__=='__main__':main()
