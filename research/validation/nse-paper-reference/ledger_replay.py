"""Offline accounting stress case. Never register this retrospective replay as forward evidence."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from decimal import Decimal as D
import json
import multiprocessing
from pathlib import Path
import tempfile

import pandas as pd

from run import (EXTENDED_SESSION, HERE, audit, cash_report, digest, release_summary,
                 trading_hours, utc)
from data.models import MarketDataBundle
from paper.models import Deployment
from paper.service import PaperService
from research.workspace import ResearchRequest, pipeline_for


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_panel(directory, work):
    record = audit(directory, work, through=EXTENDED_SESSION)
    release_summary(record, work / 'summary.json')
    require(json.loads((work / 'summary.json').read_bytes()) ==
            json.loads((HERE / 'result-2026-12-11.json').read_bytes()), 'Unpinned source release')
    ids = {s: v['isin'] for s, v in record['instruments'].items() if s != 'NIFTYBEES.NS'}
    panel = []
    for session in record['calendar'][:70]:
        day = session['date']
        key = 'exchange_close' if day == '2026-12-07' else 'close-' + day
        receipt = record['source_receipts'][key]
        raw = (directory / receipt['sha256']).read_bytes()
        require(digest(raw) == receipt['sha256'], 'Changed cash file')
        cash = cash_report(raw, date.fromisoformat(day), ids)
        panel.append({s: row[0] for s, row in cash.items()})
    return record, panel


def stress_request(symbols):
    return ResearchRequest(name='Historical cap stress', data_mode='demo', symbols=symbols,
        hypothesis='Test accounting with a capped rank allocation on exchange reports.',
        sleeves=[dict(strategy='cross_sectional_momentum', lookback=20, budget=100)],
        initial_capital=100000, regime_enabled=False, max_asset_weight=.15,
        portfolio_method='equal', volatility_target=.6, rebalance='daily')


def freeze(record, panel):
    symbols = sorted(panel[0])
    pipeline = pipeline_for(stress_request(symbols))
    dates = pd.to_datetime([r['date'] for r in record['calendar'][:len(panel)]])

    def decide(rows):
        frames = {s: pd.DataFrame([list(map(float, r[s])) for r in rows], index=dates[:len(rows)],
                  columns=['Open', 'High', 'Low', 'Close', 'Volume']) for s in symbols}
        return pipeline.decide(MarketDataBundle(ohlcv=frames)).weights

    # Freeze December 2 after the close. Percentile >= 0.8 includes rank 8 of 10.
    prefix = decide(panel[:63])
    for i in range(44, 63):
        ratios = {s: panel[i-1][s][3] / panel[i-21][s][3] for s in symbols}
        require(len(set(ratios.values())) == 10, 'Tied ranks need explicit handling')
        winners = sorted(symbols, key=ratios.get)[-3:]
        for s in symbols:
            expected = .15 if s in winners else 0.
            require(abs(prefix.iloc[i][s] - expected) < 1e-12, f'Rank or cap differs at {i} for {s}')
    changed = panel[:63] + [{s: (*row[:3], row[1], row[4]) for s, row in day.items()}
                            for day in panel[63:]]
    require(all(a != b for a, b in zip(changed[63:], panel[63:])), 'Future shock was ineffective')
    for rows in (panel, changed):
        pd.testing.assert_frame_equal(prefix, decide(rows).iloc[:63], check_exact=True)
    return prefix.iloc[-1].to_dict()


def feed_for(record, panel, index, *, start_index=62, stop_index=71):
    sessions, bars = [], []
    for i in range(start_index, stop_index):
        row = record['calendar'][i]
        day = row['date']
        opened, closed = trading_hours(day)
        start, end = [f'{day}T{t}:00+05:30' for t in (opened, closed)]
        payout = '21:00' if day == '2026-11-08' else '16:00'
        sessions.append(dict(date=day, open=start, close=end,
                             settlement=row['settlement'] + f'T{payout}:00+05:30'))
        if i <= index:
            at = (utc(end) + timedelta(minutes=5)).isoformat()
            for symbol, (o, h, low, c, volume) in panel[i].items():
                bars.append(dict(symbol=symbol, session=day, start=start, end=end, received_at=at,
                                 open=float(o), high=float(h), low=float(low), close=float(c), volume=int(volume)))
    return dict(provider='offline_nse', source='NSE final reports, hypothetical receipt and payout clock',
                market='IN', price_basis='raw', interval='1d', calendar_version='CMPT77281',
                rules_version='historical-stress-v1', sessions=sessions, bars=bars,
                generated_at=at, actions_complete_through=at)


def service(root, feed):
    return PaperService(root, lambda cfg: feed, lambda: feed['generated_at'])


def resume(root, key, feeds, before):
    paper = service(root, feeds[0])
    require(paper.get(key) == before, 'Pending state changed across process boundary')
    states = []
    for i, feed in enumerate(feeds):
        paper = service(root, feed)
        paper.process(key)
        state = paper.get(key)
        require(not state['exceptions'], str(state['exceptions']))
        paper.process(key)
        require(paper.get(key) == state, 'Duplicate poll changed account')
        states.append(state['accounts']['0'])
        if i == 0:
            paper.control(key, 'liquidate')
    return states

def reconcile(panel, weights, states, calendar):
    cash, payouts = D(100000), {}
    held, basis, fills, partial = {}, {}, [], []
    entry = {s: int(D(15000) / panel[63][s][3]) for s, w in weights.items() if w}
    report = []

    def check(actual, expected):
        require(abs(D(str(actual)) - expected) < D('.005'), f'{actual} differs from {expected}')

    for i, account in enumerate(states, 64):
        day = calendar[i]['date']
        require(calendar[i-1]['settlement'] == day, 'Expected next-session payout')
        # The modeled 16:00 payout is later than both the close and the poll.
        for due_date in list(payouts):
            if due_date < day:
                cash += payouts.pop(due_date)
        for s in sorted(entry):
            capacity = int(panel[i-1][s][4] * D('.000008'))
            price = panel[i][s][0] * (D('1.0005') if i == 64 else D('.9995'))
            if i == 64:
                nav = cash + sum(held[t] * panel[i][t][0] for t in held)
                qty = min(entry[s], capacity, int(nav * D('.15') / price))
                basis[s] = price * qty * D('1.001')
                held[s] = qty
                cash -= basis[s]
            else:
                qty = min(held[s], capacity)
                if 0 < qty < held[s]:
                    partial.append(dict(day=day, symbol=s, sold=qty, remaining=held[s]-qty))
                if qty:
                    basis[s] *= D(held[s]-qty) / held[s]
                    held[s] -= qty
                    payout = calendar[i]['settlement']
                    payouts[payout] = payouts.get(payout, D(0)) + price * qty * D('.999')
            if qty:
                fills.append((s, 'BUY' if i == 64 else 'SELL', qty, price, day))
            position = account['positions'][s]
            require(position['quantity'] == held[s], 'Share balance mismatch')
            check(position['cost'], basis[s])
            if not held[s]:
                require(position['cost'] == 0, 'Residual basis')
        require(len(account['fills']) == len(fills), 'Fill count mismatch')
        for actual, (s, side, qty, price, when) in zip(account['fills'], fills):
            require((actual['symbol'], actual['side'], actual['quantity']) == (s, side, qty), 'Fill mismatch')
            require(utc(actual['market_at']) == utc(when + 'T09:15:00+05:30'), 'Wrong opening')
            check(actual['price'], price)
            check(actual['fee'], qty * price * D('.001'))
        due = sum(payouts.values(), D(0))
        check(account['cash'], cash)
        check(sum(r['amount'] for r in account['unsettled']), due)
        check(account['nav'], cash + due + sum(held[s] * panel[i][s][3] for s in held))
        report.append(dict(date=day, shares=sum(held.values()), settled_inr=f'{cash:.2f}', pending_inr=f'{due:.2f}'))
    require(partial and not any(held.values()) and due == 0, 'Incomplete partial-sale exercise')
    return dict(orders=entry, partial_sales=partial, fill_count=len(fills), ledger=report)


def replay(directory):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        record, panel = load_panel(directory, work)
        weights = freeze(record, panel)
        cfg = Deployment(name='Retrospective stress', market='IN', currency='INR', provider='offline_nse',
            universe=sorted(weights), participation=.000008, max_asset_weight=.15,
            strategies=[dict(name='Frozen December 2 allocation', adapter='allocation',
                             reference=record['raw_price_baseline_sha256'], parameters=dict(weights=weights))])
        feed = feed_for(record, panel, 62)
        root = work / 'paper'
        paper = service(root, feed)
        key = paper.create(cfg)['id']
        paper.control(key, 'activate')
        feed.update(feed_for(record, panel, 63))
        paper.process(key)
        before = paper.get(key)
        pending = before['accounts']['0']['orders']
        require(pending and all(o['status'] == 'pending' for o in pending), 'Expected pending purchases')
        feeds = [feed_for(record, panel, i) for i in range(64, 70)]
        with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context('spawn')) as pool:
            states = pool.submit(resume, root, key, feeds, before).result()
        exported = paper.ledger.export(key)
        require(exported['state']['accounts']['0'] == states[-1], 'Export differs from child process')
        result = reconcile(panel, weights, states, record['calendar'])
        require({o['symbol']: o['quantity'] for o in pending} == result['orders'], 'Projected order mismatch')
        return dict(scope='Retrospective NSE stress, modeled receipts and payouts, no broker',
                    forward_observations=0, source_receipts_sha256=digest(record['source_receipts']),
                    prefixes_checked=19, future_sessions_changed=7, **result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    result = replay(parser.parse_args().directory)
    require(result == json.loads((HERE / 'ledger-result.json').read_bytes()), 'Historical ledger changed')
    print(json.dumps(result, indent=2))
