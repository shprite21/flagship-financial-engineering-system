"""Derive a compact learning reference from the original six-equity forecast study."""
import argparse
import json
from pathlib import Path

import numpy as np

from run import HERE, digest, load_snapshot, write_json
from evidence.storage import digest as record_digest
from qresearch.regimes import RegimeConfig, regimes
from qresearch.service import PROVENANCE


def build(prices, manifest):
    protocol = json.loads((HERE / 'protocol.json').read_text())
    archived_path = HERE / 'results/regime-forecast-score.json'
    archived = json.loads(archived_path.read_text())
    frame, source = load_snapshot(prices, manifest, protocol)
    if (source['panel_sha256'] != archived['panel_sha256'] or source['manifest_sha256'] != archived['manifest_sha256']
            or digest(HERE / 'protocol.json') != archived['protocol_sha256']
            or PROVENANCE['source_hashes']['regimes.py'] != archived['regime_source']
            or PROVENANCE['dependencies'] != archived['dependencies']):
        raise ValueError('Panel, release, model or dependency identity differs from the archived study')
    config = RegimeConfig(**archived['configuration'])
    result = regimes(config, dict(assets=archived['assets'], currency='USD', synthetic=False), frame)
    scored = result['results']['Next-session downside forecast']
    rows = scored['observations']
    timeline = [[r['origin_date'], r['date'], r['fit'], r['negative_return']] for r in rows]
    if record_digest(timeline) != archived['chronology_sha256']:
        raise ValueError('Forecast chronology differs from the archived study')
    for metric, expected in archived['metrics'].items():
        np.testing.assert_allclose(scored['metrics'][metric], expected, rtol=0, atol=1e-12)
    # Select by fit order alone, including the last origin before the first refit.
    first_by_fit = {}
    for i, row in enumerate(rows):
        first_by_fit.setdefault(row['fit'], i)
    first, second, third = list(first_by_fit.values())[:3]
    scores = [rows[i] for i in (first, second-1, second, third)]
    origins = {r['date']: r for r in result['results']['HMM allocation']['regimes']}
    fits = {fit['fit']:fit for fit in result['fits']}
    shown = []
    for row in scores:
        origin, fit = origins[row['origin_date']], fits[row['fit']]
        labels = [fit['state_labels'][str(i)] for i in range(len(fit['transition']))]
        trend = labels.index('trend')
        next_trend = sum(origin[label]*fit['transition'][i][trend] for i, label in enumerate(labels))
        np.testing.assert_allclose(next_trend, origin['next_trend'], rtol=0, atol=1e-12)
        for prob, loss in [('probability', 'hmm_brier'), ('baseline_probability', 'baseline_brier')]:
            np.testing.assert_allclose((row[prob]-row['negative_return'])**2, row[loss], rtol=0, atol=1e-12)
        shown.append({key: origin[key] for key in ('date','fit','next_trend',*labels)})
    fixture = dict(study=archived['study'], summary_sha256=digest(archived_path), assets=archived['assets'],
                   panel_sha256=archived['panel_sha256'], captured_utc=archived['captured_utc'],
                   start=archived['first'], end=archived['last'], metrics=archived['metrics'],
                   paired_interval=archived['paired_mean_improvement_95'],
                   fits=[{k: fits[i][k] for k in ('fit','last_date','state_labels','transition')}
                         for i in dict.fromkeys(row['fit'] for row in scores)], origins=shown, scores=scores)
    return {'id':record_digest(fixture), **fixture}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('prices','manifest','output'):
        parser.add_argument('--'+arg, required=True, type=Path)
    args = parser.parse_args()
    write_json(args.output, build(args.prices, args.manifest))
