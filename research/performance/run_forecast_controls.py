"""Fixed ARIMA(1,0,0) on hourly returns and shallow tree controls."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits
from run_sentiment import block_mean_interval


def ar_forecast(hourly, training, evaluation, horizon):
    pairs = pd.concat([hourly.shift(1),hourly],axis=1).loc[training].dropna().to_numpy()
    c,b = np.linalg.lstsq(np.column_stack([np.ones(len(pairs)),pairs[:,0]]),pairs[:,1],rcond=None)[0]
    x = hourly.loc[evaluation].to_numpy()
    total = np.zeros_like(x)
    for _ in range(horizon):
        x = c+b*x
        total += x
    return total,float(c),float(b)


@threadpool_limits.wrap(limits=1)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    old=Path(__file__).parent/'results/sentiment-v1'
    protocol=json.loads((old/'protocol.json').read_text())
    for file,sha in protocol['source_hashes'].items():
        if hashlib.sha256((args.source/file).read_bytes()).hexdigest()!=sha:
            raise ValueError('Source mismatch')
    config=dict(max_iter=60,max_leaf_nodes=5,min_samples_leaf=80,learning_rate=.05,
                l2_regularization=1.,early_stopping=False,random_state=42)
    out=args.output
    out.mkdir(exist_ok=False,parents=True)
    protocol.update(models=['arima100','tree_price','tree_text'],targets=['log_return'],
                    tree=config,ar='conditional least squares with intercept on hourly log returns')
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2))
    manifest=json.loads((args.source/'manifest.json').read_text())
    frame=pd.read_csv(args.source/'features.csv',parse_dates=['time']).set_index('time')
    old_predictions=pd.read_csv(old/'predictions.csv',parse_dates=['time'])
    log=np.log(frame.close)
    hourly=log.diff()
    rows=[];trials=[];shift=[];calibration=[]
    for fold in protocol['folds']:
        train=frame.loc[fold['train_start']:fold['train_end']].index
        test=frame.loc[fold['test_start']:fold['test_end']].index
        if train.max()+pd.Timedelta(hours=5)>=test.min():
            raise ValueError('Overlapping labels')
        for part,dates in [('training',train),('evaluation',test)]:
            sample=frame.loc[dates]
            observed=sample.sentiment.where(sample.has_posts.astype(bool))
            shift.append(dict(fold=fold['fold'],part=part,coverage=float(observed.notna().mean()),
                observed_mean=float(observed.mean()),hourly_sd=float(hourly.loc[dates].std())))
        for h in protocol['horizons']:
            target=log.shift(-h)-log
            actual=target.loc[test].to_numpy()
            for name in protocol['models']:
                params={}
                if name=='arima100':
                    pred,c,b=ar_forecast(hourly,train,test,h)
                    params=dict(intercept=c,ar=b)
                else:
                    cols=manifest['price_only_features' if name=='tree_price' else 'features']
                    model=HistGradientBoostingRegressor(**config).fit(frame.loc[train,cols],target.loc[train])
                    pred=model.predict(frame.loc[test,cols])
                trials.append(dict(fold=fold['fold'],horizon=h,model=name,status='completed',**params))
                rows.append(pd.DataFrame(dict(time=test,phase=fold['phase'],fold=fold['fold'],horizon=h,model=name,
                    actual_return=actual,predicted_return=pred,price_error=frame.close.loc[test].to_numpy()*(np.exp(pred)-np.exp(actual)))))
    data=pd.concat(rows,ignore_index=True)
    summary=[]
    for (phase,h,name),g in data.groupby(['phase','horizon','model']):
        base=data if name=='tree_text' else old_predictions
        ref='tree_price' if name=='tree_text' else 'price_only'
        base=base[(base.phase==phase)&(base.horizon==h)&(base.model==ref)]
        if not np.array_equal(g.time.to_numpy(),base.time.to_numpy()) or not np.allclose(g.actual_return,base.actual_return):
            raise ValueError('Unmatched targets')
        err=g.predicted_return-g.actual_return
        summary.append(dict(phase=phase,horizon=int(h),model=name,reference=ref,
            price_mae=float(g.price_error.abs().mean()),price_rmse=float(np.sqrt(np.mean(g.price_error**2))),
            return_r2_vs_zero=float(1-(err**2).sum()/(g.actual_return**2).sum()),
            difference=block_mean_interval(abs(g.price_error.to_numpy())-abs(base.price_error.to_numpy()),block=24)))
    for (phase,h,name),g in old_predictions.groupby(['phase','horizon','model']):
        for i,b in g.groupby(np.minimum(9,(10*g.directional_probability).astype(int))):
            calibration.append(dict(phase=phase,horizon=int(h),model=name,decile=int(i),count=len(b),
                mean_probability=float(b.directional_probability.mean()),frequency=float(b.event.mean())))
    data.to_csv(out/'predictions.csv',index=False)
    for name,body in [('results',summary),('calibration',calibration),('shift',shift),('trials',trials)]:
        (out/(name+'.json')).write_text(json.dumps(body,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
