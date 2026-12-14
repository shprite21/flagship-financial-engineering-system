"""Additional paired stresses on new seeds with fixed, explicit loss weights."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from run_hedging import SimulationConfig, path, simulate


def summarize(frame):
    rows = []
    for scenario,g in frame.groupby('scenario'):
        g = g.assign(cost=g.hedge_fees+g.hedge_slippage)
        control = g[g.policy=='fixed_threshold'].set_index('seed').sort_index()
        for policy,group in g.groupby('policy'):
            data = group.set_index('seed').sort_index()
            if not data.index.equals(control.index) or not data.index.is_unique:
                raise ValueError('Unpaired paths')
            # Dimensionless equal weights relative to fixed-threshold scenario scales.
            def scales(x):
                return np.array([x.cost.mean(),x.delta_rmse_shares.mean(),x.net_pnl.std(),
                                 np.sqrt(x.mean_squared_contracts.mean())])
            record = dict(scenario=scenario,policy=policy,paths=len(data),
                          loss=float(np.mean(scales(data)/scales(control))))
            for key in ['cost','delta_rmse_shares','net_pnl','liquidation_adjusted_pnl']:
                d = data[key]-control[key]
                record[key] = dict(mean=float(data[key].mean()),change=float(d.mean()),
                                   se=float(d.std()/np.sqrt(len(data))),
                                   ci95=(d.mean()+np.array([-1.96,1.96])*d.std()/np.sqrt(len(data))).tolist())
            rows.append(record)
    return rows


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    out=parser.parse_args().output
    out.mkdir(exist_ok=False,parents=True)
    protocol=dict(seeds=list(range(41000,41128)),policies=['fixed_threshold','risk_optimized'],
        scenarios={'reference':[1,.25,1],'slow':[3,.25,1],'adverse':[1,1.,1],'expensive':[1,.25,5]},
        fields=['hedge_delay','adverse_strength','hedge_slippage_bps'],parameters=SimulationConfig().model_dump(),
        objective='Equal average of ratios to fixed threshold for hedge cost, mean delta RMSE, marked P&L SD and RMS contracts.',
        status='Exploratory stress. Loss specified after v1, before stress seeds. Marginal normal paired intervals.')
    (out/'protocol.json').write_text(json.dumps(protocol,indent=2))
    rows=[]
    for name,(lag,adverse,slip) in protocol['scenarios'].items():
        for seed in protocol['seeds']:
            cfg=SimulationConfig(seed=seed,hedge_slippage_bps=slip)
            spots=path(cfg,'gbm')
            for policy in protocol['policies']:
                result=simulate(cfg.model_copy(update={'hedge_policy':policy}),spots=spots,
                                hedge_delay=lag,adverse_strength=adverse)['results']['Options simulation']
                rows.append(dict(seed=seed,scenario=name,policy=policy,**result['metrics'],
                                 mean_squared_contracts=np.mean([r['contracts']**2 for r in result['equity']])))
        pd.DataFrame(rows).to_csv(out/'trials.csv',index=False)
    old=pd.read_csv(Path(__file__).parent/'results/hedging-v1/trials.csv')
    (out/'results.json').write_text(json.dumps(dict(stress=summarize(pd.DataFrame(rows)),
        retrospective=summarize(old[old.partition=='unseen_simulation'])),indent=2,allow_nan=False))


if __name__=='__main__':
    main()
