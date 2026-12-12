"""Matched multi-target NLP ablations on explicitly retrospective aggregates."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge, LogisticRegression
from sklearn.metrics import balanced_accuracy_score
from threadpoolctl import threadpool_limits
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
from qresearch.sentiment_research import aggregate_extensions
from qresearch.research_validation import block_mean_interval


def pipeline(model):
    return make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True,add_indicator=True),StandardScaler(),model)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    manifest=json.loads((args.source/'manifest.json').read_text())
    frame=pd.read_csv(args.source/'features.csv',parse_dates=['time']).set_index('time')
    frame=aggregate_extensions(frame)
    price_cols=manifest['price_only_features'];sent_cols=manifest['features']
    enhanced=sent_cols+['sentiment_surprise','sentiment_acceleration','activity_surprise','sentiment_trend_interaction']
    columns={'price_only':price_cols,'sentiment_original':sent_cols,'sentiment_extended':enhanced}
    folds=json.loads((args.source/'folds.json').read_text())
    posts=pd.read_csv(args.source/'input_posts.csv')
    first_seen=pd.to_datetime(posts.observed_at,utc=True,format='mixed')
    timely=int((first_seen<frame.index.max()).sum())
    protocol=dict(status='Retrospective exploratory ablation; original holdout already inspected',
        availability='Published aggregates use publication-time alignment; not first-seen historical features',
        raw_posts=len(posts),posts_first_seen_before_final_origin=timely,production_sentiment='blocked: no timely first-seen sample',
        models=['zero_return','historical_mean',*columns],horizons=[1,2,3,4,5],
        targets=['log_return','direction_probability','realized_variance','absolute_log_return','return_quantiles'],
        ridge_alpha=100,logistic_C=1,quantiles=[.1,.9],folds=folds,
        source_hashes={name:hashlib.sha256((args.source/name).read_bytes()).hexdigest() for name in ['features.csv','manifest.json','folds.json']})
    (args.output/'protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    log=np.log(frame.close);hourly=log.diff();rows=[];trials=[]
    with threadpool_limits(1):
        for h in range(1,6):
            future=log.shift(-h)-log
            rv=sum(hourly.shift(-i)**2 for i in range(1,h+1))
            target=pd.DataFrame({'return':future,'variance':rv,'magnitude':abs(future)})
            for fold in folds:
                train=(frame.index>=pd.Timestamp(fold['train_start']))&(frame.index<=pd.Timestamp(fold['train_end']))&target.notna().all(axis=1)
                test=(frame.index>=pd.Timestamp(fold['test_start']))&(frame.index<=pd.Timestamp(fold['test_end']))&target.notna().all(axis=1)
                y=target.loc[train].to_numpy();actual=target.loc[test].to_numpy();prices=frame.loc[test,'close'].to_numpy()
                for name in protocol['models']:
                    if name in columns:
                        x=frame.loc[train,columns[name]];xt=frame.loc[test,columns[name]]
                        model=pipeline(Ridge(alpha=100));model.fit(x,y)
                        prediction=model.predict(xt);residual=y[:,0]-model.predict(x)[:,0]
                        direction=pipeline(LogisticRegression(C=1,max_iter=1000,random_state=42))
                        direction.fit(x,(y[:,0]>0).astype(int));prob=direction.predict_proba(xt)[:,1]
                    else:
                        prediction=np.broadcast_to(y.mean(axis=0),(len(actual),3)).copy()
                        if name=='zero_return':
                            prediction[:,0]=0
                            prediction[:,1]=hourly.pow(2).rolling(24).mean().loc[test].to_numpy()*h
                        residual=y[:,0]-(0 if name=='zero_return' else y[:,0].mean())
                        prob=np.full(len(actual),(y[:,0]>0).mean())
                    prediction[:,1:]=np.maximum(prediction[:,1:],1e-12)
                    low=prediction[:,0]+np.quantile(residual,.1)
                    high=prediction[:,0]+np.quantile(residual,.9)
                    trials.append(dict(horizon=h,fold=fold['fold'],model=name,train_rows=int(train.sum()),test_rows=int(test.sum()),status='completed'))
                    for j,time in enumerate(frame.index[test]):
                        rows.append(dict(time=time.isoformat(),horizon=h,fold=fold['fold'],phase=fold['phase'],model=name,
                            actual_return=float(actual[j,0]),predicted_return=float(prediction[j,0]),
                            price_error=float(prices[j]*(np.exp(prediction[j,0])-np.exp(actual[j,0]))),
                            directional_probability=float(prob[j]),event=int(actual[j,0]>0),
                            variance=float(actual[j,1]),variance_forecast=float(prediction[j,1]),
                            magnitude_error=float(prediction[j,2]-actual[j,2]),q10=float(low[j]),q90=float(high[j])))
            print(f'Completed horizon {h}',flush=True)
    data=pd.DataFrame(rows);data.to_csv(args.output/'predictions.csv',index=False)
    summary=[]
    for (h,phase,name),g in data.groupby(['horizon','phase','model']):
        err=g.predicted_return-g.actual_return
        base=data[(data.horizon==h)&(data.phase==phase)&(data.model=='zero_return')]
        price=data[(data.horizon==h)&(data.phase==phase)&(data.model=='price_only')]
        qloss=[]
        for q,col in [(.1,'q10'),(.9,'q90')]:
            e=g.actual_return-g[col];qloss.append(float(np.mean((q-(e<0))*e)))
        summary.append(dict(horizon=int(h),phase=phase,model=name,observations=len(g),
            price_mae=float(abs(g.price_error).mean()),price_rmse=float(np.sqrt(np.mean(g.price_error**2))),
            return_r2_vs_zero=float(1-np.sum(err**2)/np.sum(g.actual_return**2)),
            forecast_skill_mae=float(1-abs(g.price_error).mean()/abs(base.price_error).mean()),
            balanced_accuracy=float(balanced_accuracy_score(g.event,g.directional_probability>=.5)),
            brier=float(np.mean((g.directional_probability-g.event)**2)),quantile_loss=qloss,
            interval_coverage=float(((g.actual_return>=g.q10)&(g.actual_return<=g.q90)).mean()),
            variance_qlike=float(np.mean(np.log(g.variance_forecast)+g.variance/g.variance_forecast)),
            magnitude_mae=float(abs(g.magnitude_error).mean()),
            paired_mae_minus_price=block_mean_interval(abs(g.price_error.to_numpy())-abs(price.price_error.to_numpy()),block=24)))
    (args.output/'results.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    (args.output/'trials.json').write_text(json.dumps(trials,indent=2)+'\n')


if __name__=='__main__':main()
