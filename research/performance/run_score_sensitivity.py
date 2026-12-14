"""Re-estimate intervals at higher Monte Carlo precision without changing forecasts."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd

HERE=Path(__file__).parent


def resample(values,block,count,seed):
    n,k=values.shape
    rng=np.random.default_rng(seed)
    # Precompute circular window sums. Last block is truncated exactly at n.
    prefix=np.vstack([np.zeros(k),np.cumsum(np.vstack([values,values[:block]]),axis=0)])
    full,tail=divmod(n,block)
    sums=prefix[block:block+n]-prefix[:n]
    partial=prefix[tail:tail+n]-prefix[:n]
    draws=np.empty((count,k))
    for start in range(0,count,512):
        batch=draws[start:start+512]
        idx=rng.integers(n,size=(len(batch),full+int(tail>0)))
        batch[:]=sums[idx[:,:full]].sum(axis=1)
        if tail:
            batch+=partial[idx[:,-1]]
    return draws/n


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    out=parser.parse_args().output
    source=HERE/'results/risk-v1/forecasts.csv'
    frame=pd.read_csv(source)
    protocol=dict(status='Post-study dependence and resampling sensitivity, unchanged forecast panel',
        dataset_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        blocks=[10,20,40],replications=50000,seed=1729,contrasts=14,alpha=.05,
        dates=[frame.date.min(),frame.date.max()])
    out.mkdir(exist_ok=False,parents=True)
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2))
    frame['joint']=np.log(frame.es)+(frame['var']+(frame.loss-frame['var']).clip(lower=0)/(1-frame.confidence))/frame.es-1
    pivot=frame.pivot(index='date',columns=['confidence','model'],values='joint')
    keys=[k for k in pivot if k[1]!='gaussian']
    differences=np.column_stack([pivot[c,m]-pivot[c,'gaussian'] for c,m in keys])
    if not np.isfinite(differences).all() or len(keys)!=14:
        raise ValueError('Incomplete forecast comparison')
    rows=[]
    for block in protocol['blocks']:
        draws=resample(differences,block,protocol['replications'],protocol['seed'])
        alpha=.05/(2*len(keys))
        lower,upper=np.quantile(draws,[alpha,1-alpha],axis=0)
        for j,(c,model) in enumerate(keys):
            rows.append(dict(model=model,confidence=float(c),block=block,mean=float(differences[:,j].mean()),
                interval=[float(lower[j]),float(upper[j])]))
    (out/'results.json').write_text(json.dumps(rows,indent=2,allow_nan=False))
    print([r for r in rows if r['model']=='filtered_historical'])


if __name__=='__main__':
    main()
