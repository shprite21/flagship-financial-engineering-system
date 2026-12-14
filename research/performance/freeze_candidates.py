"""Freeze inactive comparison specifications. Never connect, register orders or start a feed."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from prepare_prospective import ROOT, PaperService, review_export, Store

HERE=Path(__file__).parent
FOLDER=HERE/'prospective'


def snapshot():
    registration=json.loads((FOLDER/'registration.json').read_text())
    review=registration['paper_review']
    def disabled(_):
        raise ValueError('No prospective feed enabled')
    service=PaperService(ROOT/'.data/performance-paper',disabled)
    current=review_export(service.ledger.export(review['deployment_id']))
    if current!=review or current['status']!='draft':
        raise ValueError('Draft differs from registration')
    specs=[]
    for role,folder,models,files in [
        ('risk_shadow','risk-v1',['gaussian','filtered_historical'],
          ['tail_forecasts','risk_simulation','econometrics','portfolio_design','research_validation']),
        ('equity_research','controls-v1',['hmm','static'],['regimes','cointegration','equity_account'])]:
        inputs=[ROOT/'apps/engine/qresearch'/(file+'.py') for file in files]
        if role=='equity_research':
            inputs.extend((ROOT/'apps/engine/qresearch/origins/regime/strategies').glob('*.py'))
        inputs.append(HERE/'results'/folder/'protocol.json')
        config=json.loads(inputs[-1].read_text())
        spec=dict(role=role,models=models,config=config,active=False,external_execution_allowed=False,
            source_hashes={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(inputs)})
        if role=='risk_shadow':
            spec.update(primary='95% paired FZ0 change',secondary='99% coverage and transition counts',
                rule='252 prior complete log returns, equal exposures, one-day horizon, decay 0.94. Record before next outcome.')
        else:
            spec.update(rule='Expanding forward filter, every 21 sessions, no volatility overlay, same static schedule',
                blocker='Dated eligibility and short-account parity required')
        specs.append(spec)
    return dict(registration_hash=review['terminal_event_hash'],specifications=specs)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--verify',action='store_true')
    args=parser.parse_args()
    target=FOLDER/'specifications-v1.json'
    result=snapshot()
    store=Store(ROOT/'.data/performance-registry')
    if args.verify:
        saved=json.loads(target.read_text())
        if saved['snapshot']!=result or store.get(saved['id'],'inactive_specifications')!=result:
            raise ValueError('Frozen inputs or code changed')
        print('Inactive specifications and paper export verified')
    else:
        with target.open('x') as stream:
            json.dump(dict(id=store.put('inactive_specifications',result),snapshot=result),stream,indent=2)


if __name__=='__main__':
    main()

