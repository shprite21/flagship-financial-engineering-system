"""Predeclared synthetic cost-risk frontier with disjoint seed partitions."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
from qresearch.option_simulation import SimulationConfig, simulate

POLICIES=['none','frequency','fixed_threshold','adaptive','cost_band','risk_optimized']
SCENARIOS=['gbm','stochastic_volatility','jump_diffusion','volatility_shock','thin_liquidity']


def path(cfg,scenario):
    rng=np.random.default_rng(cfg.seed)
    dt=1/(252*cfg.steps_per_day)
    prices=[cfg.spot]; variance=cfg.volatility**2
    for step in range(cfg.steps):
        sigma=cfg.volatility
        if scenario=='stochastic_volatility':
            variance=max(1e-8,variance+3*(cfg.volatility**2-variance)*dt+.5*np.sqrt(variance*dt)*rng.normal())
            sigma=np.sqrt(variance)
        if scenario=='volatility_shock' and step>=cfg.steps//2:
            sigma*=2
        change=(cfg.drift-.5*sigma**2)*dt+sigma*np.sqrt(dt)*rng.normal()
        if scenario=='jump_diffusion':
            # Zero-mean log jumps, deliberately a stress rather than risk-neutral pricing.
            change+=rng.poisson(15*dt)*rng.normal(0,.04)
        prices.append(prices[-1]*np.exp(change))
    return np.array(prices)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args(); args.output.mkdir(parents=True,exist_ok=False)
    partitions={'development':range(10000,10064),'validation':range(20000,20064),'unseen_simulation':range(30000,30256)}
    protocol=dict(status='synthetic research, not market profitability',policies=POLICIES,scenarios=SCENARIOS,
        seeds={k:list(v) for k,v in partitions.items()},parameters=SimulationConfig().model_dump(),
        selection='No selected winner: report all policies and Pareto dominance separately by scenario and partition',
        objective='hedge_cost + .01 * mean_squared_delta * spot^2 * implied_volatility^2 * dt; also report marked P&L dispersion and inventory risk',
        convergence='Report 64/128/256-prefix paired standard errors. Precision target 10 shares for delta RMSE difference; if unmet label unresolved, never pick a favorable prefix.',
        source_hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__),ROOT/'apps/engine/qresearch/option_simulation.py']})
    (args.output/'protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    rows=[]
    for partition,seeds in partitions.items():
        for scenario in SCENARIOS:
            for seed in seeds:
                base=SimulationConfig(seed=seed)
                if scenario=='thin_liquidity':
                    base=base.model_copy(update={'hedge_slippage_bps':5.,'arrival_probability':.3,'mean_quantity':6.})
                spots=path(base,scenario)
                for policy in POLICIES:
                    cfg=base.model_copy(update={'hedge_policy':policy})
                    result=simulate(cfg,spots=spots)['results']['Options simulation']
                    metrics=result['metrics']
                    metrics['mean_squared_contracts']=float(np.mean([r['contracts']**2 for r in result['equity']]))
                    rows.append(dict(partition=partition,scenario=scenario,seed=seed,policy=policy,**metrics))
            pd.DataFrame(rows).to_csv(args.output/'trials.csv',index=False)
            print(f'Completed {partition}/{scenario}: {len(rows)} trials',flush=True)
    frame=pd.DataFrame(rows)
    summary=[]; convergence=[]
    for (partition,scenario),group in frame.groupby(['partition','scenario'],sort=False):
        control=group[group.policy=='fixed_threshold'].sort_values('seed')
        means=group.groupby('policy').mean(numeric_only=True)
        for policy in POLICIES:
            data=group[group.policy==policy].sort_values('seed')
            delta=data.delta_rmse_shares.to_numpy()-control.delta_rmse_shares.to_numpy()
            cost=float((data.hedge_fees+data.hedge_slippage).mean())
            risk=float(data.delta_rmse_shares.mean())
            dominated=any((v.hedge_fees+v.hedge_slippage)<=cost and v.delta_rmse_shares<=risk
                          and ((v.hedge_fees+v.hedge_slippage)<cost or v.delta_rmse_shares<risk)
                          for p,v in means.iterrows() if p!=policy)
            summary.append(dict(partition=partition,scenario=scenario,policy=policy,paths=len(data),
                delta_rmse=risk,hedge_cost=cost,marked_pnl=float(data.net_pnl.mean()),
                pnl_sd=float(data.net_pnl.std()),liquidation_pnl=float(data.liquidation_adjusted_pnl.mean()),
                inventory_mse=float(data.mean_squared_contracts.mean()),pareto_dominated=bool(dominated),
                paired_delta_difference=float(delta.mean()),paired_standard_error=float(delta.std(ddof=1)/np.sqrt(len(delta)))))
            if partition=='unseen_simulation':
                for n in [64,128,256]:
                    convergence.append(dict(scenario=scenario,policy=policy,paths=n,
                        paired_delta_mean=float(delta[:n].mean()),paired_standard_error=float(delta[:n].std(ddof=1)/np.sqrt(n))))
    (args.output/'results.json').write_text(json.dumps(dict(summary=summary,convergence=convergence),indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
