"""Non-overlapping five-session risk, sufficient-tail EVT, stress and convergence."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.stats import norm
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
from qresearch.tail_forecasts import forecast
from qresearch.risk_diagnostics import evt_tail,gaussian_components
from qresearch.research_validation import risk_scores,coverage_tests,block_mean_interval


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prices',required=True,type=Path);parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    expected=json.loads((ROOT/'research/validation/protocol.json').read_text())['snapshot_sha256']
    if hashlib.sha256(args.prices.read_bytes()).hexdigest()!=expected:raise ValueError('Wrong snapshot')
    assets=['MSFT','JPM','XOM','JNJ','PG']
    prices=pd.read_csv(args.prices,parse_dates=['date']).set_index('date')[assets].loc[:'2025-12-31']
    logs=np.log(prices).diff().dropna();simple=prices.pct_change().dropna();losses=-simple.mean(axis=1)
    start=logs.index.get_loc(pd.Timestamp('2020-01-02'));stop=len(logs)
    protocol=dict(status='exploratory',horizon=5,origin_step=5,overlap=False,window=252,paths=10000,
        seed=53021,evt_window=1000,evt_threshold=.95,evt_minimum_exceedances=50,confidences=[.95,.99],
        convergence_dates=[str(logs.index[i].date()) for i in [start,(start+stop)//2,stop-1]],
        convergence_paths=[5000,10000,20000],convergence_seeds=[53021,53022,53023],
        crises={'covid_2020':['2020-02-19','2020-03-23'],'inflation_2022':['2022-01-03','2022-12-30'],'tariff_2025':['2025-04-02','2025-04-09']},
        source_hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__),ROOT/'apps/engine/qresearch/risk_diagnostics.py',ROOT/'apps/engine/qresearch/tail_forecasts.py']},
        dataset_sha256=expected)
    (args.output/'protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    rows=[];evt=[]
    for i in range(start,stop-4,5):
        prediction=forecast(logs.iloc[i-252:i].to_numpy(),horizon=5,paths=10000)
        realized=-np.expm1(logs.iloc[i:i+5].sum().to_numpy()).mean()
        for model,levels in prediction.items():
            for c,v in levels.items():rows.append(dict(date=str(logs.index[i].date()),information_through=str(logs.index[i-1].date()),
                horizon_end=str(logs.index[i+4].date()),model=model,confidence=float(c),loss=float(realized),**v))
    pd.DataFrame(rows).to_csv(args.output/'multiday.csv',index=False)
    for i in range(start,stop):
        train=losses.iloc[i-1000:i].to_numpy()
        for c in [.95,.99]:
            fit=evt_tail(train,c)
            z=norm.ppf(c);mu=train.mean();sd=train.std(ddof=1)
            evt.append(dict(date=str(logs.index[i].date()),confidence=c,actual=float(losses.iloc[i]),
                gaussian_var=float(mu+z*sd),gaussian_es=float(mu+sd*norm.pdf(z)/(1-c)),**fit))
    (args.output/'evt.json').write_text(json.dumps(evt,indent=2,allow_nan=False)+'\n')
    summaries=[]
    data=pd.DataFrame(rows)
    for (model,c),g in data.groupby(['model','confidence']):
        scores=risk_scores(g.loss.to_numpy(),g['var'].to_numpy(),g.es.to_numpy(),c)
        summaries.append(dict(model=model,confidence=c,**coverage_tests(g.loss>g['var'],c),
            fz0=float(scores['fz0'].mean()),es_identification=block_mean_interval(scores['es_identification'],block=4),
            caveat='Five-session non-overlapping outcomes; 99% tail contains few events, so power is low'))
    evt_summary=[]
    for c in [.95,.99]:
        g=pd.DataFrame([x for x in evt if x['confidence']==c and x['available']])
        if g.empty:
            evt_summary.append(dict(confidence=c,matched_dates=0,failed_fits=sum(x['confidence']==c for x in evt),status='no eligible fits'))
            continue
        a=risk_scores(g.actual.to_numpy(),g['var'].to_numpy(),g.es.to_numpy(),c)
        b=risk_scores(g.actual.to_numpy(),g.gaussian_var.to_numpy(),g.gaussian_es.to_numpy(),c)
        evt_summary.append(dict(confidence=c,matched_dates=len(g),failed_fits=sum(not x['available'] for x in evt if x['confidence']==c),
            fz0=float(a['fz0'].mean()),gaussian_fz0=float(b['fz0'].mean()),
            paired_fz0=block_mean_interval(a['fz0']-b['fz0']),**coverage_tests(g.actual>g['var'],c)))
    stresses={}
    train=simple.iloc[-252:].to_numpy();weights=np.full(5,.2)
    for name,kwargs in [('baseline',{}),('double_volatility',dict(volatility_multiplier=2)),('correlation_90pct',dict(correlation=.9))]:
        stresses[name]=gaussian_components(train,weights,**kwargs)
    crises={}
    for name,(a,b) in protocol['crises'].items():
        r=simple.loc[a:b];wealth=(1+r.mean(axis=1)).cumprod()
        crises[name]=dict(observations=len(r),equal_weight_daily_reset_return=float(wealth.iloc[-1]-1),
            largest_daily_loss=float((-r.mean(axis=1)).max()),scope='Historical scenario, not a prospective forecast')
    convergence=[]
    for date in protocol['convergence_dates']:
        i=logs.index.get_loc(pd.Timestamp(date));train=logs.iloc[i-252:i].to_numpy()
        for paths in protocol['convergence_paths']:
            for seed in protocol['convergence_seeds']:
                predictions=forecast(train,paths=paths,seed=seed)
                for model,levels in predictions.items():
                    for c,v in levels.items():convergence.append(dict(date=date,paths=paths,seed=seed,model=model,confidence=float(c),**v))
    pd.DataFrame(convergence).to_csv(args.output/'convergence.csv',index=False)
    output=dict(multiday=summaries,evt=evt_summary,stress=stresses,crises=crises,
        liquidity_stress=dict(status='blocked by unavailable reliable historical spread/depth inputs',synthetic_substitution=False),
        evt_short_window=evt_tail(losses.iloc[-252:].to_numpy()))
    (args.output/'results.json').write_text(json.dumps(output,indent=2,allow_nan=False)+'\n')
    print('Completed non-overlapping horizons, EVT, components, crises and convergence')


if __name__=='__main__':main()
