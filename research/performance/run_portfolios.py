"""Common-account allocation comparisons; preserve every failed fit."""
import argparse
import json
from pathlib import Path
import sys
import hashlib
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
from qresearch.portfolio_research import allocate,POLICIES
from qresearch.equity_account import AccountConfig,simulate_account


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--prices',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    expected=json.loads((ROOT/'research/validation/protocol.json').read_text())['snapshot_sha256']
    if hashlib.sha256(args.prices.read_bytes()).hexdigest()!=expected:raise ValueError('Wrong panel')
    assets=['KO','XOM','JPM','MSFT','JNJ','WMT']
    frame=pd.read_csv(args.prices);frame=frame[frame.date>='2018-01-01'].reset_index(drop=True)
    prices=frame[assets].to_numpy(float);dates=frame.date.tolist();n=len(prices)
    start=int(np.flatnonzero(frame.date>='2021-01-04')[0])-1
    returns=prices[1:]/prices[:-1]-1
    protocol=dict(status='exploratory; no untouched historical holdout',assets=assets,
        policies=list(POLICIES),windows=[126,252,504],cost_bps=[0,2,5,10,20],
        rebalance_every=21,risky_fraction=.9,relative_position_cap=.45,
        covariance='ledoit_wolf',borrow_rate=.03,expected_return='formation arithmetic mean',
        black_litterman_views='No external views: equal-weight equilibrium prior, risk aversion 4',
        turnover_regularization='Mean-variance/robust/BL use 5bp amortized across 21 sessions; preceding target drift approximation',
        trials=150,dataset_sha256=expected)
    (args.output/'protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    summaries=[];fits=[];daily=[]
    for window in protocol['windows']:
        for policy in POLICIES:
            targets=np.zeros((n,1,len(assets)));mask=np.zeros(n,dtype=bool)
            previous=np.full(len(assets),1/len(assets));last=start
            for i in range(start,n-1,21):
                drift=previous*prices[i]/prices[last];previous=drift/drift.sum()
                try:
                    weights,diagnostics=allocate(returns[i-window:i],policy,previous,cap=.45)
                    fits.append(dict(window=window,policy=policy,date=dates[i],status='completed',weights=weights.tolist(),**diagnostics))
                    previous=weights;last=i
                    targets[i,0]=.9*weights;mask[i]=True
                except ValueError as exc:
                    fits.append(dict(window=window,policy=policy,date=dates[i],status='failed',reason=str(exc)))
                    # Hold actual existing positions when estimation fails; never substitute a winner.
            for cost in protocol['cost_bps']:
                cfg=AccountConfig(commission_bps=.4*cost,slippage_bps=.6*cost)
                account=simulate_account(prices,dates,targets,[policy],assets,cfg,start=start,decision_mask=mask)
                equity=pd.DataFrame(account['equity']);nav=equity.equity.to_numpy()
                ret=nav[1:]/nav[:-1]-1
                trades=account['trades'];turnover=sum(abs(t['quantity'])*t['price'] for t in trades if t['accepted'])/cfg.initial_cash/(len(ret)/252)
                summaries.append(dict(window=window,policy=policy,cost_bps=cost,**account['metrics'],
                    annual_notional_over_initial_capital=turnover,realized_volatility=float(ret.std(ddof=1)*np.sqrt(252)),
                    empirical_daily_var95=float(np.quantile(-ret,.95)),
                    empirical_daily_es95=float(np.mean(np.sort(-ret)[-int(np.ceil(.05*len(ret))):]))))
                daily.extend(dict(date=dates[start+j+1],window=window,policy=policy,cost_bps=cost,net_return=float(v),equity=float(nav[j+1])) for j,v in enumerate(ret))
            print(f'Completed {window}/{policy}',flush=True)
    pd.DataFrame(daily).to_csv(args.output/'daily.csv',index=False)
    (args.output/'fits.json').write_text(json.dumps(fits,indent=2,allow_nan=False)+'\n')
    (args.output/'results.json').write_text(json.dumps(summaries,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':main()
