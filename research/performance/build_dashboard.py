"""Compact, auditable view of actual experiments for the existing Evidence page."""
import hashlib
import json
from pathlib import Path
HERE=Path(__file__).resolve().parent


def load(name):return json.loads((HERE/'results'/name).read_text())
def one(rows,**criteria):
    matches=[r for r in rows if all(r.get(k)==v for k,v in criteria.items())]
    if len(matches)!=1:raise ValueError(f'Expected one result for {criteria}, found {len(matches)}')
    return matches[0]


def main():
    regime=load('regime-v1/results.json');risk=load('risk-v1/results.json');hedge=load('hedging-v1/results.json')
    portfolio=load('portfolio-v1/results.json');sentiment=load('sentiment-v1/results.json')
    baseline=one(regime['results'],specification='original',arm='hmm',cost_bps=5)
    monthly=one(regime['results'],specification='monthly',arm='hmm',cost_bps=5)
    static=one(regime['results'],specification='monthly',arm='static',cost_bps=5)
    before=one(risk['results'],model='gaussian',confidence=.99)
    after=one(risk['results'],model='filtered_historical',confidence=.99)
    fixed=one(hedge['summary'],partition='unseen_simulation',scenario='gbm',policy='fixed_threshold')
    candidate=one(hedge['summary'],partition='unseen_simulation',scenario='gbm',policy='risk_optimized')
    linear=one(sentiment,horizon=1,phase='holdout',model='price_only')
    text=one(sentiment,horizon=1,phase='holdout',model='sentiment_extended')
    paths=['regime-v1/results.json','risk-v1/results.json','hedging-v1/results.json','portfolio-v1/results.json','sentiment-v1/results.json','spreads-v3/results.json']
    paths.extend(['controls-v1/results.json','diagnostics-v1/results.json','stress-v1/results.json','forecast-controls-v1/results.json'])
    controls=load('controls-v1/results.json')
    output=dict(schema=1,status='Exploratory research · version 1',
        notice='Historical periods were previously inspected. Synthetic trials do not demonstrate executable market returns. No external execution is active.',
        regime=dict(baseline=baseline,monthly=monthly,monthly_static=static,
            targeted_hmm=one(controls,policy='hmm_vol5',cost_bps=5)['sharpe'],
            targeted_static=one(controls,policy='static_vol5',cost_bps=5)['sharpe'],
            interval=one(regime['comparisons'],specification='monthly',arm='hmm')['paired_daily_return']['interval'],
            classification='Promising but statistically inconclusive'),
        risk=dict(baseline_rate=before['rate'],candidate_rate=after['rate'],baseline_score=before['fz0'],candidate_score=after['fz0'],
            paired_interval=after['paired_fz0_minus_gaussian']['interval'],classification='Promising but statistically inconclusive'),
        hedge=dict(baseline=fixed,candidate=candidate,classification='Synthetic cost reduction; risk superiority unconfirmed'),
        portfolio=[{k:r[k] for k in ['policy','sharpe','annualized_return','realized_volatility']} for r in portfolio if r['window']==252 and r['cost_bps']==5],
        sentiment=dict(price_only_mae=linear['price_mae'],extended_mae=text['price_mae'],classification='No demonstrated improvement',
            timely_posts=load('sentiment-v1/protocol.json')['posts_first_seen_before_final_origin'],limitation='All raw posts were first observed after the historical window.'),
        spreads=dict(classification='No demonstrated improvement',note='Cointegration families stayed in cash; the separately evaluated PCA family had negative net Sharpe. Historical borrow and liquidity eligibility remain unavailable.'),
        source_hashes={p:hashlib.sha256((HERE/'results'/p).read_bytes()).hexdigest() for p in paths})
    (HERE/'dashboard.json').write_text(json.dumps(output,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':main()
