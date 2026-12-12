"""Create derived research figures and a hash-addressed evidence inventory.

No raw price panels, posts, credentials or personal account data are published.
Existing experiments, including rejected v1 spread results, remain in the inventory.
"""
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess
import sys
import zipfile
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'apps/engine'))
from evidence.storage import Store


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(name):return json.loads((HERE/'results'/name).read_text())
def clean_json(value):
    if isinstance(value,dict):return {k:clean_json(v) for k,v in value.items()}
    if isinstance(value,list):return [clean_json(v) for v in value]
    if isinstance(value,float) and not np.isfinite(value):return None
    return value


def main():
    figures=HERE/'figures';figures.mkdir(exist_ok=True)
    plt.rcParams.update({'font.size':10,'figure.dpi':140,'savefig.dpi':180,'axes.spines.top':False,'axes.spines.right':False})
    colors=['#2563eb','#7c3aed','#0891b2','#d97706','#475569','#be185d','#0f766e','#9333ea','#b45309','#334155']
    def save(name):
        plt.tight_layout();plt.savefig(figures/(name+'.png'));plt.savefig(figures/(name+'.svg'));plt.close()
    regime=pd.read_csv(HERE/'results/regime-v1/daily.csv',parse_dates=['date'])
    fig,axes=plt.subplots(3,1,figsize=(10,10),sharex=True)
    for color,(name,data) in zip(colors,regime[(regime.cost_bps==5)&(regime.arm=='hmm')].groupby('specification',sort=False)):
        nav=(1+data.net_return).cumprod();peak=np.maximum.accumulate(np.r_[1.,nav])[1:]
        axes[0].plot(data.date,nav,color=color,label=name)
        axes[1].plot(data.date,100*(nav/peak-1),color=color)
        roll=data.net_return.rolling(126)
        axes[2].plot(data.date,np.sqrt(252)*roll.mean()/roll.std(),color=color)
    axes[0].set_title('HMM turnover ablations · inspected 2021–2025 history · 5 bp one-way cost')
    axes[0].set_ylabel('Wealth / initial capital');axes[0].legend(ncol=3)
    axes[1].set_ylabel('Drawdown (%)');axes[2].set_ylabel('126-session Sharpe');save('regime-equity-drawdown')
    metrics=pd.DataFrame(read('regime-v1/results.json')['results'])
    fig,axes=plt.subplots(1,2,figsize=(11,4))
    for color,(name,g) in zip(colors,metrics[metrics.arm=='hmm'].groupby('specification',sort=False)):
        axes[0].plot(g.cost_bps,g.sharpe,marker='o',label=name,color=color)
        axes[1].plot(g.cost_bps,g.annual_turnover,marker='o',label=name,color=color)
    axes[0].set_ylabel('Net annualized Sharpe');axes[1].set_ylabel('Annual traded notional / equity')
    for ax in axes:ax.set_xlabel('One-way execution cost (bp)')
    axes[0].legend(fontsize=8);save('regime-cost-turnover')
    hedge=pd.DataFrame(read('hedging-v1/results.json')['summary'])
    fig,axes=plt.subplots(1,2,figsize=(11,4))
    for ax,scenario in zip(axes,['gbm','volatility_shock']):
        for color,(_,row) in zip(colors,hedge[(hedge.partition=='unseen_simulation')&(hedge.scenario==scenario)].iterrows()):
            ax.scatter(row.hedge_cost,row.delta_rmse,color=color,label=row.policy)
        ax.set_title(scenario+' · 256 unseen simulation seeds');ax.set_xlabel('Mean hedge costs ($)');ax.set_ylabel('Mean residual delta RMSE (shares)')
    axes[0].legend(fontsize=8);save('hedge-cost-risk')
    risk=pd.read_csv(HERE/'results/risk-v1/forecasts.csv',parse_dates=['date'])
    fig,axes=plt.subplots(2,1,figsize=(11,7),sharex=True)
    for ax,model in zip(axes,['gaussian','filtered_historical']):
        data=risk[(risk.model==model)&(risk.confidence==.99)]
        ax.plot(data.date,data.loss*100,color='#94a3b8',linewidth=.5,label='Realized loss')
        ax.plot(data.date,data['var']*100,color='#2563eb',linewidth=.8,label='Prior 99% VaR')
        ax.plot(data.date,data.es*100,color='#7c3aed',linewidth=.8,label='Prior 99% ES')
        hits=data.loss>data['var'];ax.scatter(data.date[hits],data.loss[hits]*100,color='#b91c1c',s=10,label='VaR breach')
        ax.set_title(model);ax.set_ylabel('Loss (% of fixed exposure)');ax.legend(ncol=4,fontsize=8)
    save('risk-breach-timeline')
    risk_summary=pd.DataFrame(read('risk-v1/results.json')['results'])
    fig,axes=plt.subplots(1,2,figsize=(12,4))
    for color,c in zip(colors,[.95,.99]):
        g=risk_summary[risk_summary.confidence==c]
        axes[0].plot(g.model,g.rate,marker='o',color=color,label=f'{c:.0%}')
        axes[1].plot(g.model,[x['mean'] for x in g.es_calibration],marker='o',color=color,label=f'{c:.0%}')
    axes[0].set_ylabel('Observed breach fraction');axes[1].set_ylabel('Mean ES identification residual')
    for ax in axes:ax.tick_params(axis='x',rotation=65);ax.legend()
    save('risk-calibration')
    portfolios=pd.DataFrame(read('portfolio-v1/results.json'))
    table=portfolios[portfolios.cost_bps==5].pivot(index='policy',columns='window',values='sharpe')
    fig,ax=plt.subplots(figsize=(6,6));im=ax.imshow(table.to_numpy(),cmap='viridis',aspect='auto')
    ax.set_xticks(range(len(table.columns)),table.columns);ax.set_yticks(range(len(table.index)),table.index)
    for i in range(len(table.index)):
        for j in range(len(table.columns)):ax.text(j,i,f'{table.iloc[i,j]:.2f}',ha='center',va='center',color='white')
    ax.set_xlabel('Formation sessions');ax.set_title('Allocation net Sharpe · 5 bp · surviving six-stock universe');fig.colorbar(im,ax=ax);save('portfolio-window-stability')
    sentiment=pd.DataFrame(read('sentiment-v1/results.json'))
    fig,ax=plt.subplots(figsize=(9,5))
    for color,(model,g) in zip(colors,sentiment[sentiment.phase=='holdout'].groupby('model',sort=False)):
        ax.plot(g.horizon,g.price_mae,marker='o',label=model,color=color)
    ax.set_xlabel('Forecast horizon (hours)');ax.set_ylabel('Price MAE ($)');ax.set_title('BTC retrospective ablation · previously inspected final segment')
    ax.legend();save('sentiment-forecast-comparison')

    # Content-addressed store uses FES's existing immutable artifact triggers.
    store=Store(ROOT/'.data/performance-registry')
    experiments=[]
    for folder in sorted((HERE/'results').iterdir()):
        if not folder.is_dir():continue
        paths=[p for p in folder.rglob('*') if p.is_file() and p.name!='manifest.json']
        protocol=json.loads((folder/'protocol.json').read_text())
        review=json.loads((folder/'review.json').read_text()) if (folder/'review.json').exists() else None
        status=review.get('status','rejected') if review else ('exploratory completed' if (folder/'results.json').exists() else 'incomplete')
        body=dict(name=folder.name,status=status,protocol=protocol,
            files={p.relative_to(HERE).as_posix():digest(p) for p in sorted(paths)},
            review=review)
        key=store.put('research_experiment',body)
        trial_records=[]
        if (folder/'trials.json').exists():
            trial_records=json.loads((folder/'trials.json').read_text())
        elif (folder/'trials.csv').exists():
            trial_records=pd.read_csv(folder/'trials.csv').to_dict('records')
        elif (folder/'fits.json').exists():
            trial_records=json.loads((folder/'fits.json').read_text())
        elif (folder/'forecasts.csv').exists():
            trial_records=pd.read_csv(folder/'forecasts.csv').to_dict('records')
        elif (folder/'multiday.csv').exists():
            trial_records=pd.read_csv(folder/'multiday.csv').to_dict('records')
            if (folder/'evt.json').exists():trial_records+=json.loads((folder/'evt.json').read_text())
            if (folder/'convergence.csv').exists():trial_records+=pd.read_csv(folder/'convergence.csv').to_dict('records')
        elif folder.name.startswith('regime-'):
            trial_records=json.loads((folder/'results.json').read_text())['results']
        trial_ids=[]
        for ordinal,record in enumerate(trial_records):
            # Normalize pandas missing fields to JSON null without losing failed trials.
            clean=clean_json(record)
            trial_ids.append(store.put('research_trial',dict(experiment=key,ordinal=ordinal,status=record.get('status','completed'),record=clean)))
        experiments.append(dict(id=key,trial_count=len(trial_ids),trial_ids=trial_ids,**body))
    sources=[*list((ROOT/'apps/engine/qresearch').rglob('*.py')),*list(HERE.glob('*.py'))]
    source_map={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(sources)}
    source_id=hashlib.sha256(json.dumps(source_map,sort_keys=True).encode()).hexdigest()
    archive=ROOT/'.data/performance-registry'/f'source-{source_id}.zip'
    if not archive.exists():
        with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as zipped:
            for p in sources:zipped.write(p,p.relative_to(ROOT).as_posix())
    inventory=dict(schema=1,experiments=experiments,
        git_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip(),dirty=True,
        source_snapshot_sha256=digest(archive),source_files=source_map,
        source_capture='Post-execution checkpoint; original run-specific fingerprints remain in each protocol. No claim that a dirty tree is identified by commit alone.',
        libraries={p:version(p) for p in ['numpy','pandas','scipy','statsmodels','scikit-learn','hmmlearn','matplotlib']},
        python=platform.python_version(),baseline_manifest_sha256=digest(HERE/'baseline-manifest.json'),
        figures={p.relative_to(HERE).as_posix():digest(p) for p in sorted(figures.glob('*'))})
    identity=store.put('research_publication',inventory)
    (HERE/'registry.json').write_text(json.dumps(dict(publication_id=identity,**inventory),indent=2)+'\n')
    print(f'Registered {len(experiments)} experiments and {len(inventory["figures"])} figures: {identity}')


if __name__=='__main__':main()
