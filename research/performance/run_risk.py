"""Exploratory matched rolling risk comparison on the frozen private panel."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import platform
from importlib.metadata import version
import subprocess

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'apps/engine'))
import numpy as np
import pandas as pd
from qresearch.tail_forecasts import forecast, MODELS
from qresearch.research_validation import risk_scores, coverage_tests, block_mean_interval


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prices', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--paths', type=int, default=10000)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    expected = json.loads((ROOT/'research/validation/protocol.json').read_text())['snapshot_sha256']
    observed = hashlib.sha256(args.prices.read_bytes()).hexdigest()
    if observed != expected:
        raise ValueError('Input differs from frozen baseline dataset')
    assets = ['MSFT', 'JPM', 'XOM', 'JNJ', 'PG']
    panel = pd.read_csv(args.prices, parse_dates=['date']).set_index('date')[assets]
    if not panel.index.is_monotonic_increasing or panel.index.has_duplicates or panel.isna().any().any() or (panel<=0).any().any():
        raise ValueError('Invalid dated price panel')
    returns = np.log(panel).diff().dropna()
    protocol = dict(schema=1, status='exploratory; historical dates previously inspected',
        hypothesis='Dynamic scaling and heavier tails improve matched joint VaR/ES loss',
        assets=assets, dates=['2020-01-02', '2025-12-31'], window=252, paths=args.paths,
        confidences=[.95,.99], horizon=1, seed=53021, models=list(MODELS),
        student_df=5, decay=.94, bootstrap_block=20, dataset_sha256=observed,
        git_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip(),
        source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
                       [Path(__file__), ROOT/'apps/engine/qresearch/tail_forecasts.py',
                        ROOT/'apps/engine/qresearch/research_validation.py']},
        libraries={name:version(name) for name in ['numpy','pandas','scipy','statsmodels']},
        python=platform.python_version())
    # Register the entire fixed comparison before reading any evaluation outcomes.
    (args.output/'protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    rows=[]
    try:
        for date in returns.loc['2020-01-02':'2025-12-31'].index:
            i=returns.index.get_loc(date)
            if i<252:
                raise ValueError('Insufficient formation data')
            predictions=forecast(returns.iloc[i-252:i].to_numpy(), paths=args.paths)
            loss=-np.expm1(returns.iloc[i].to_numpy()).mean()
            for model, levels in predictions.items():
                for level, values in levels.items():
                    rows.append(dict(date=date.date().isoformat(), information_through=returns.index[i-1].date().isoformat(),
                        model=model,confidence=float(level),loss=float(loss),**values))
            if len(rows)%1600==0:
                print(f'{date.date()}: {len(rows)//16} forecasts',flush=True)
    except Exception as exc:
        pd.DataFrame(rows).to_csv(args.output/'partial-forecasts.csv',index=False)
        (args.output/'failure.json').write_text(json.dumps(dict(error=type(exc).__name__,message=str(exc))))
        raise
    frame=pd.DataFrame(rows)
    frame.to_csv(args.output/'forecasts.csv',index=False)
    summaries=[]
    for confidence in [.95,.99]:
        base=frame[(frame.model=='gaussian')&(frame.confidence==confidence)]
        base_score=risk_scores(base.loss.to_numpy(),base['var'].to_numpy(),base.es.to_numpy(),confidence)
        for model in MODELS:
            data=frame[(frame.model==model)&(frame.confidence==confidence)]
            score=risk_scores(data.loss.to_numpy(),data['var'].to_numpy(),data.es.to_numpy(),confidence)
            tests=coverage_tests(data.loss.to_numpy()>data['var'].to_numpy(),confidence)
            summaries.append(dict(model=model,confidence=confidence,**tests,
                mean_var=float(data['var'].mean()),mean_es=float(data.es.mean()),
                quantile_loss=float(score['quantile'].mean()),fz0=float(score['fz0'].mean()),
                es_calibration=block_mean_interval(score['es_identification']),
                paired_fz0_minus_gaussian=block_mean_interval(score['fz0']-base_score['fz0'],confidence=1-.05/14)))
    result=dict(protocol=protocol,results=summaries,limitations=[
        'Revised prices and surviving universe; no confirmatory historical holdout.',
        'Fixed hypothetical exposures, not a self-financing executed portfolio.',
        'Fixed df and decay are registered specifications, not optimally calibrated parameters.',
        'Bootstrap intervals condition on fitted forecasts; no refitting uncertainty.',
        'One-day block bootstrap is distributionally equivalent to historical resampling; not an independent model advantage.'])
    (args.output/'results.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print(json.dumps([dict(model=x['model'],confidence=x['confidence'],rate=x['rate'],fz0=x['fz0']) for x in summaries]))


if __name__=='__main__':
    main()
