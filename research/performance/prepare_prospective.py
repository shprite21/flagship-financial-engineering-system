"""Register one inactive control in an isolated FES paper store; never activate."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'apps/engine'))
from paper.service import PaperService
from paper.models import Deployment,StrategySpec
from paper.research_review import review_export
from evidence.storage import Store


def main():
    folder=Path(__file__).resolve().parent/'prospective'
    folder.mkdir(exist_ok=True)
    destination=folder/'registration.json'
    if destination.exists():raise SystemExit('Registration already exists; refusing duplicate')
    assets=['KO','XOM','JPM','MSFT','JNJ','WMT']
    def no_feed(_):raise ValueError('No prospective feed activated')
    service=PaperService(ROOT/'.data/performance-paper',no_feed)
    config=Deployment(name='Research control: frozen monthly equal weight',market='US',currency='USD',
        provider='unconfigured',universe=assets,rebalance='monthly',commission_bps=2,slippage_bps=3,
        max_asset_weight=.2,max_gross=.95,
        strategies=[StrategySpec(name='Equal weight control',adapter='allocation',reference='performance-portfolio-v1-equal',
            parameters={'weights':{a:.9/len(assets) for a in assets}})])
    snapshots=dict(research_protocol='research/performance/results/portfolio-v1/protocol.json',
        role='Prospective control only; surviving historical universe is not an eligibility source',
        limitations=['Requires dated raw-price feed and explicit activation by the user.',
                    'Prospective next-open accounting differs from retrospective next-close proxies.'])
    registered=service.create(config,snapshots=snapshots)
    exported=service.ledger.export(registered['id'])
    # Keep source/input archive private; publication contains no personal financial state.
    report=review_export(exported)
    store=Store(ROOT/'.data/performance-registry')
    candidates=[dict(name='Monthly HMM',classification='Awaiting prospective validation',
        active=False,external_execution_allowed=False,blocker='Short-capable causal adapter parity and dated borrow metadata not established'),
        dict(name='Filtered historical tail-risk forecast',classification='Promising but statistically inconclusive',
        active=False,external_execution_allowed=False,mode='shadow forecasts only',blocker='Timestamped forward feed not configured'),
        dict(name='Monthly equal-weight control',classification='Awaiting prospective validation',
        active=False,external_execution_allowed=False,deployment_id=registered['id'])]
    identities=[store.put('research_candidate',c) for c in candidates]
    destination.write_text(json.dumps(dict(candidates=candidates,candidate_ids=identities,paper_review=report),indent=2)+'\n')
    print('Registered inactive research control; 30/60/90-session reports await actual observations')


if __name__=='__main__':main()
