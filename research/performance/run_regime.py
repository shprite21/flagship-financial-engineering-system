"""Registered cost/turnover ablation of the existing HMM and static controls."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import hashlib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
spec=importlib.util.spec_from_file_location('baseline_runner',ROOT/'research/validation/run.py')
baseline=importlib.util.module_from_spec(spec); spec.loader.exec_module(baseline)
from qresearch.regimes import RegimeConfig, regimes
from qresearch.research_validation import block_mean_interval


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--prices',type=Path,required=True)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(); args.output.mkdir(parents=True,exist_ok=False)
    original=json.loads((ROOT/'research/validation/protocol.json').read_text())
    panel,provenance=baseline.load_snapshot(args.prices,args.manifest,original)
    assets=original['regime']['assets']
    history=dict(assets=assets,synthetic=False,currency='USD')
    specs={'original':{},'weekly':{'rebalance_every':5},'monthly':{'rebalance_every':21},
           'smoothed_weekly':{'rebalance_every':5,'target_smoothing':.2,'no_trade_band':.05},
           'diagonal_weekly':{'rebalance_every':5,'covariance_type':'diag'}}
    protocol=dict(hypothesis='Reduce turnover without changing raw strategy signals; compare HMM and static arms at every cost',
        status='exploratory fixed ablations, no holdout selection',specifications=specs,cost_bps=[0,2,5,10,20],
        annual_borrow_rate=.03,provenance=provenance,
        attempted_specifications=50,source_sha256=hashlib.sha256((ROOT/'apps/engine/qresearch/regimes.py').read_bytes()).hexdigest())
    (args.output/'protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    records=[]; ledgers=[]
    with threadpool_limits(1):
        for name,params in specs.items():
            for cost in protocol['cost_bps']:
                cfg=RegimeConfig(initial_train=504,refit_every=126,iterations=200,seed=42,
                    commission_bps=.4*cost,slippage_bps=.6*cost,**params)
                result=regimes(cfg,history,panel)
                accounts={'hmm':result['results']['HMM allocation'],'static':result['baseline_account']}
                for arm,account in accounts.items():
                    daily=baseline.ledger(account,0,.6*cost)
                    record=dict(specification=name,arm=arm,cost_bps=cost,**baseline.statistics(daily.net_return.to_numpy()),
                        annual_turnover=float(daily.turnover.mean()*252),
                        annual_execution_cost=float(daily.execution_cost_fraction.mean()*252),
                        annual_borrow_cost=float(daily.borrow_cost_fraction.mean()*252))
                    records.append(record)
                    ledgers.append(daily.reset_index().assign(specification=name,arm=arm,cost_bps=cost))
                print(f'Completed {name} at {cost}bp',flush=True)
    frame=pd.concat(ledgers,ignore_index=True)
    frame.to_csv(args.output/'daily.csv',index=False)
    comparisons=[]
    for name in specs:
        for arm in ['hmm','static']:
            a=frame[(frame.specification==name)&(frame.arm==arm)&(frame.cost_bps==5)]
            b=frame[(frame.specification=='original')&(frame.arm==arm)&(frame.cost_bps==5)]
            comparisons.append(dict(specification=name,arm=arm,
                paired_daily_return=block_mean_interval(a.net_return.to_numpy()-b.net_return.to_numpy(),confidence=.995)))
    (args.output/'results.json').write_text(json.dumps(dict(results=records,comparisons=comparisons),indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
