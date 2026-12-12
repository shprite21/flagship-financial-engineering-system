"""Build a two-signal UI check from a copied historical development snapshot."""
import argparse
import re
import shutil
from pathlib import Path

from apps.research_api import ResearchWorkspace
from research.workspace import ResearchRequest


def create(root, parent_id):
    if not re.fullmatch(r'\d{8}T\d{6}Z-[a-f0-9]{8}', parent_id):
        raise ValueError('Supply an archived research run ID')
    source = Path(__file__).resolve().parents[3] / '.data/flagship/experiments' / parent_id
    root.mkdir(parents=True, exist_ok=False)
    (root / parent_id).mkdir()
    for name in ('job.json', 'result.json', 'prices.csv', 'benchmark.csv'):
        shutil.copyfile(source / name, root / parent_id / name)
    workspace = ResearchWorkspace(root)
    try:
        parent = workspace.get(parent_id)
        request = ResearchRequest.model_validate({
            **parent['request'], 'snapshot_run_id': parent_id, 'name': 'Historical sleeve handoff check',
            'hypothesis': 'Exercise paper setup after a split between momentum and moving-average signals.',
            'sleeves': [dict(strategy='time_series_momentum', lookback=63, budget=65),
                        dict(strategy='moving_average_trend', lookback=20, budget=35)],
        })
        run = workspace.submit(request)
    finally:
        workspace.executor.shutdown(wait=True)
    result = workspace.get(run['run_id'])
    if result['status'] != 'completed':
        raise RuntimeError(result['error'])
    if result['snapshot_sha256'] != parent['snapshot_sha256']:
        raise RuntimeError('Historical price fingerprint changed during replay')
    return result['run_id']


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('parent')
    args = parser.parse_args()
    print(create(args.root, args.parent))
