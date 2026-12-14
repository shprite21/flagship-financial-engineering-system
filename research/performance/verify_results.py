"""Independent audit of stored metrics and optional private registry. No FES imports."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
RESULTS=HERE/'results'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(kind,body):
    raw=json.dumps(dict(kind=kind,body=body),sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def require(condition,label):
    if not condition:
        raise ValueError(label)


def close(a,b):
    np.testing.assert_allclose(a,b,rtol=1e-8,atol=1e-10)


def audit_registry(private):
    doc=read(HERE/'registry.json')
    pub=doc.pop('publication_id')
    require(identity('research_publication',doc)==pub,'Publication digest mismatch')
    require(sha(HERE/'baseline-manifest.json')==doc['baseline_manifest_sha256'],'Baseline changed')
    for name,digest in {**doc['figures'],**doc['related']}.items():
        require(sha(HERE/name)==digest,name)
    for name,digest in doc['source_files'].items():
        require(sha(ROOT/name)==digest,name)
    expected={}
    for study in doc['experiments']:
        key=study.pop('id')
        trials=study.pop('trial_ids')
        require(study.pop('trial_count')==len(trials),'Trial count')
        require(identity('research_experiment',study)==key,study['name'])
        for name,digest in study['files'].items():
            require(sha(HERE/name)==digest,name)
        for index,t in enumerate(trials):
            expected[t]=(key,index)
    if private:
        archive=ROOT/'.data/performance-baseline-v1/source-and-results.zip'
        require(sha(archive)==read(HERE/'baseline-manifest.json')['archive_sha256'],'Baseline archive')
        db=ROOT/'.data/performance-registry/registry.sqlite'
        con=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
        missing=set(expected)
        for key,body in con.execute("SELECT id,body FROM artifacts WHERE kind='research_trial'"):
            if key in missing:
                value=json.loads(body)
                require(identity('research_trial',value)==key and
                        (value['experiment'],value['ordinal'])==expected[key],key)
                missing.remove(key)
        con.close()
        require(not missing,'Missing trials')
    print(len(doc['experiments']),'experiments,',len(expected),'distinct records. Private archive and SQL checked:',private)


def check_ledgers():
    for folder,keys in [('controls-v1',['policy']),('regime-v1',['specification','arm']),
                        ('portfolio-v1',['window','policy']),('spreads-v3',['fold','family'])]:
        path=RESULTS/folder
        rows=read(path/'results.json')
        if isinstance(rows,dict):
            rows=rows['results']
        columns=keys+['cost_bps']
        index={tuple(row[k] for k in columns):row for row in rows}
        data=pd.read_csv(path/'daily.csv')
        require(len(index)==len(rows)==data.groupby(columns).ngroups,folder)
        for key,g in data.groupby(columns):
            require(g.date.is_monotonic_increasing and g.date.is_unique,'Chronology')
            r=g.net_return.to_numpy()
            nav=np.r_[1,np.cumprod(1+r)]
            row=index[key]
            close(nav[-1]-1,row['total_return'])
            close(nav[-1]**(252/len(r))-1,row.get('cagr',row.get('annualized_return')))
            if row['sharpe'] is None:
                require(np.std(r)<1e-12,'Missing Sharpe')
            else:
                close(r.mean()/r.std(ddof=1)*np.sqrt(252),row['sharpe'])
            if 'turnover' in g:
                close(g.turnover.mean()*252,row['annual_turnover'])
        if folder=='controls-v1':
            original=pd.read_csv(RESULTS/'regime-v1/daily.csv').query("specification=='monthly'")
            for arm in ['static','hmm']:
                close(data[data.policy==arm].net_return,original[original.arm==arm].net_return)
        print(folder,len(rows),'ledger checks')
    activity=read(RESULTS/'diagnostics-v1/activity.json')
    spreads=pd.DataFrame(read(RESULTS/'spreads-v3/results.json'))
    for record in activity:
        group=spreads[(spreads.cost_bps==record['cost_bps'])&(spreads.family==record['family'])]
        close(sum(x['net'] for x in record['episode_detail']),group.net_pnl.sum())


def check_forecasts():
    for folder,file,key in [('risk-v1','forecasts','results'),('risk-extensions-v2','multiday','multiday')]:
        path=RESULTS/folder
        data=pd.read_csv(path/(file+'.csv'))
        require((data.information_through<data.date).all(),'Information clock')
        require(data.groupby('date').loss.nunique().max()==1,'Unmatched risk losses')
        for row in read(path/'results.json')[key]:
            c=row['confidence']
            g=data[(data.model==row['model'])&(data.confidence==c)]
            require(len(g)==row['observations'] and g.date.is_unique,'Risk sample')
            if 'horizon_end' in g:
                require((g.horizon_end.to_numpy()[:-1]<g.date.to_numpy()[1:]).all(),'Overlapping risk horizons')
            excess=(g.loss-g['var']).clip(lower=0)
            require((excess>0).sum()==row['breaches'],'Coverage')
            close((np.log(g.es)+(g['var']+excess/(1-c))/g.es-1).mean(),row['fz0'])
    for folder in ['sentiment-v1','forecast-controls-v1']:
        path=RESULTS/folder
        data=pd.read_csv(path/'predictions.csv')
        require(data.groupby(['time','horizon']).actual_return.nunique().max()==1,'Unmatched returns')
        for row in read(path/'results.json'):
            g=data[(data.phase==row['phase'])&(data.model==row['model'])&(data.horizon==row['horizon'])]
            require(g.time.is_unique,'Duplicate origin')
            close(g.price_error.abs().mean(),row['price_mae'])
            close(np.sqrt((g.price_error**2).mean()),row['price_rmse'])
            close(1-((g.predicted_return-g.actual_return)**2).sum()/(g.actual_return**2).sum(),row['return_r2_vs_zero'])
    print('Checked risk and BTC forecasts')


def check_synthetic():
    path=RESULTS/'hedging-v1'
    frame=pd.read_csv(path/'trials.csv')
    require(frame.groupby('seed').partition.nunique().max()==1,'Seed leakage')
    for row in read(path/'results.json')['summary']:
        g=frame[(frame.partition==row['partition'])&(frame.scenario==row['scenario'])&(frame.policy==row['policy'])]
        require(g.seed.is_unique and len(g)==row['paths'],'Trial count')
        close((g.hedge_fees+g.hedge_slippage).mean(),row['hedge_cost'])
        close(g.delta_rmse_shares.mean(),row['delta_rmse'])
        close((g.net_pnl-g.hypothetical_closeout_cost).mean(),row['liquidation_pnl'])
    path=RESULTS/'stress-v1'
    stress=pd.read_csv(path/'trials.csv')
    require(set(stress.seed).isdisjoint(frame.seed),'Stress seed reuse')
    for row in read(path/'results.json')['stress']:
        g=stress[stress.scenario==row['scenario']]
        cost=g.assign(cost=g.hedge_fees+g.hedge_slippage).pivot(index='seed',columns='policy',values='cost')
        close((cost[row['policy']]-cost.fixed_threshold).mean(),row['cost']['change'])
    print('Checked paired simulation metrics')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--private',action='store_true')
    parser.add_argument('--metrics-only',action='store_true')
    args=parser.parse_args()
    check_ledgers()
    check_forecasts()
    check_synthetic()
    if not args.metrics_only:
        audit_registry(args.private)
