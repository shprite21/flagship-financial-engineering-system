"""Extend the pinned September–December exchange audit backwards without modifying its receipts."""
import argparse
from contextlib import closing
from decimal import Decimal as D
import json
from pathlib import Path
import sqlite3
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import tempfile

import pandas as pd

from capture import capture, clearing_rows, daily_sources, exchange, stored_bytes
from run import HERE, cash_report, press_checks, utc, digest
from ledger_replay import load_panel, require, service, stress_request, feed_for
from paper.models import Deployment
from data.models import MarketDataBundle
from research.workspace import pipeline_for, research_source_hash, clean_json

MONTHS = ('CMPT74047', 'CMPT74512', 'CMPT75013')
CALENDARS = {k: exchange(f'content/circulars/{k}.pdf') for k in MONTHS}


def inputs(directory, acquire):
    def read(routes, name):
        rows = capture(directory, routes, name) if acquire else json.loads((directory / name).read_bytes())
        if rows.keys() != routes.keys():
            raise ValueError(f'Unexpected receipt coverage in {name}')
        return rows

    receipts = read(CALENDARS, 'warmup-calendars.json')
    sessions = clearing_rows(directory, receipts, MONTHS, CALENDARS, 6, (2026100, 2026164))
    routes = {k: v for k, v in daily_sources(sessions).items() if k.startswith(('close-', 'press-'))}
    receipts.update(read(routes, 'warmup-daily.json'))
    return sessions, routes, receipts


def verify_receipts(receipts, pinned):
    if receipts.keys() != pinned.keys():
        raise ValueError('Incomplete warmup coverage')
    for key, row in receipts.items():
        if any(row.get(k) != pinned[key][k] for k in ('url', 'sha256', 'size')):
            raise ValueError(f'Warmup source differs from pinned {key}')
        utc(row['captured_utc'])


def extend(directory, work, sessions, routes, receipts):
    verify_receipts(receipts, json.loads((HERE / 'warmup-receipts.json').read_bytes()))
    record, recent = load_panel(directory, work)
    metadata = record['instruments']
    ids = {s: v['isin'] for s, v in metadata.items()}
    earlier, actions, flags = [], {}, set()
    for session in sessions:
        day = session['date']

        def read(kind):
            key = f'{kind}-{day}'
            return stored_bytes(directory, key, receipts[key], routes)

        cash = cash_report(read('close'), day, ids)
        require(all(r[2] == metadata[s]['token'] for s, r in cash.items()), f'Token changed on {day}')
        indicators = press_checks(read('press'), day, cash, actions, 'NIFTYBEES.NS')
        flags.update((s, str(day)) for s in indicators)
        earlier.append({s: r[0] for s, r in cash.items() if s != 'NIFTYBEES.NS'})
    require(flags == {(s, ex) for s, ex, _, _ in actions}, 'Corporate indicator mismatch')
    notices = []
    for (symbol, ex, record_day, purpose), reports in sorted(actions.items()):
        require(ex == record_day == reports[-1] and reports[0] < ex, 'Review notice dates')
        require(purpose == 'BUY BACK' or purpose.startswith('DIV - '), 'Review unit changes')
        notices.append(dict(symbol=symbol, ex_date=ex, purpose=purpose, first_report=reports[0]))
    calendar = [dict(r, date=str(r['date']), settlement=str(r['settlement'])) for r in sessions]
    record['calendar'] = calendar + record['calendar']
    require([r['number'] for r in record['calendar'][:135]] == list(range(2026100, 2026235)),
            'Discontinuous clearing sequence')
    require(calendar[-1]['settlement'] == record['calendar'][65]['date'], 'Calendar handoff mismatch')
    return record, earlier + recent, notices


def expected(panel, i):
    ratios = {s: panel[i-1][s][3] / panel[i-21][s][3] for s in panel[0]}
    require(len(set(ratios.values())) == 10, 'Check rank ties')
    winners = sorted(ratios, key=ratios.get)[-3:]
    return {s: .15 if s in winners else 0. for s in ratios}


def process_remaining(root, key, feed, before):
    paper = service(root, feed)
    require(paper.get(key) == before, 'Restart changed pending decisions')
    all_bars = feed['bars']
    states = []
    for n in range(128, 136):
        feed['bars'] = all_bars[:10*n]
        feed['actions_complete_through'] = feed['generated_at'] = feed['bars'][-1]['received_at']
        paper.process(key)
        state = paper.get(key)
        require(not state['exceptions'] and state['status'] == 'active', str(state['exceptions']))
        states.append(state['accounts']['0'])
    return states


def reconcile(states, calendar, panel):
    cash, payouts, held, fees = D(100000), {}, {}, D(0)
    prior = []
    for i, account in enumerate(states, 126):
        day = calendar[i]['date']
        for due in list(payouts):
            if due < day:
                cash += payouts.pop(due)
        fills = account['fills']
        require(fills[:len(prior)] == prior, 'Previous fills changed')
        for fill in fills[len(prior):]:
            symbol, qty = fill['symbol'], fill['quantity']
            buy = fill['side'] == 'BUY'
            require(utc(fill['market_at']) == utc(day+'T09:15:00+05:30') and
                    utc(fill['decision_at']) < utc(fill['market_at']), 'Noncausal fill')
            price = panel[i][symbol][0] * (D('1.0003') if buy else D('.9997'))
            fee = qty * price * D('.0002')
            require(abs(price-D(str(fill['price']))) < D('.000001') and
                    abs(fee-D(str(fill['fee']))) < D('.000001'), 'Execution cost mismatch')
            fees += fee
            held[symbol] = held.get(symbol, 0) + (qty if buy else -qty)
            if buy:
                cash -= qty * price + fee
            else:
                due = calendar[i]['settlement']
                payouts[due] = payouts.get(due, D(0)) + qty * price - fee
            require(held[symbol] >= 0 and cash >= 0, 'Borrowed shares or cash')
        prior = fills
        for s in panel[i]:
            position = account['positions'].get(s, {})
            require(position.get('quantity', 0) == held.get(s, 0), 'Share mismatch')
            if not held.get(s):
                require(position.get('cost', 0) == 0, 'Residual cost')
        pending = sum(payouts.values(), D(0))
        nav = cash + pending + sum(q * panel[i][s][3] for s, q in held.items())
        for actual, reference in ((account['cash'], cash), (account['fees'], fees),
                                  (account['nav'], nav),
                                  (sum(x['amount'] for x in account['unsettled']), pending)):
            require(abs(D(str(actual)) - reference) < D('.005'), f'Ledger mismatch on {day}')


def exercise(record, panel, root):
    symbols = sorted(panel[0])
    request = stress_request(symbols)
    cfg = Deployment(name=request.name, market='IN', currency='INR', provider='offline_nse',
        universe=symbols, max_asset_weight=.15, commission_bps=request.commission_bps,
        slippage_bps=request.slippage_bps, drawdown_limit=request.drawdown_limit,
        strategies=[dict(name=request.name, adapter='research', reference='offline-stress',
                         parameters=request.model_dump())])
    source = research_source_hash()
    components = pipeline_for(request).component_versions(source)
    snapshots = {'offline-stress': dict(request=request.model_dump(),
        source=dict(source_sha256=source, components=clean_json(components)))}

    def history(rows, count):
        feed = feed_for(record, rows, count-1, start_index=0, stop_index=136)
        feed['calendar_version'] = 'NSE historical stress 2026100-2026235'
        return feed

    feed = history(panel, 125)
    paper = service(root, feed)
    key = paper.create(cfg, snapshots)['id']
    blocked = paper.readiness(key)
    require(not blocked['ready'] and any('Insufficient portfolio warmup' in b for b in blocked['blockers']),
            str(blocked))
    feed.update(history(panel, 126))
    paper.control(key, 'activate')
    feed.update(history(panel, 127))
    paper.process(key)
    before = paper.get(key)
    first = before['accounts']['0']
    require(not before['exceptions'] and first['orders'] and not first['fills'], 'Expected initial orders')
    projected = {s: int(15000 / panel[126][s][3]) for s, w in expected(panel, 126).items() if w}
    require({o['symbol']: o['quantity'] for o in first['orders']} == projected, 'Projection mismatch')
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context('spawn')) as pool:
        states = [first] + pool.submit(process_remaining, root, key, history(panel, 135), before).result()
    exported = paper.ledger.export(key)
    require(exported['state']['accounts']['0'] == states[-1], 'Parent and child ledgers differ')
    reconcile(states, record['calendar'], panel)
    for i, account in enumerate(states, 126):
        weights = expected(panel, i)
        require(account['targets'] == weights, f'Unexpected allocation at {i}')
    fills = states[1]['fills']
    require({f['symbol'] for f in fills} == set(projected) and all(
        utc(f['market_at']) == utc(record['calendar'][127]['date']+'T09:15:00+05:30') for f in fills),
        'Expected next-open fills')
    # Recompute full history after perturbing later prices, then compare to actual prefix decisions.
    dates = pd.to_datetime([r['date'] for r in record['calendar'][:135]])
    frames = {}
    require(all(any(v[3] != v[1] for v in row.values()) for row in panel[127:]), 'Ineffective shock')
    for s in symbols:
        values = [list(map(float, r[s])) for r in panel]
        for row in values[127:]:
            row[3] = row[1]
        frames[s] = pd.DataFrame(values, index=dates, columns=['Open','High','Low','Close','Volume'])
    changed = pipeline_for(request).decide(MarketDataBundle(ohlcv=frames)).weights
    require(changed.iloc[126].to_dict() == first['targets'], 'Later prices changed first decision')
    return dict(rejected_sessions=125, accepted_sessions=126, decisions=len(states),
                first_decision=record['calendar'][126]['date'], orders=projected,
                first_fill=record['calendar'][127]['date'], simulated_fills=len(states[-1]['fills']),
                future_sessions_perturbed=8, forward_observations=0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--capture', action='store_true')
    args = parser.parse_args()
    with closing(sqlite3.connect(args.directory / 'capture.lock.sqlite', timeout=2)) as lock:
        lock.execute('BEGIN IMMEDIATE')
        sessions, routes, receipts = inputs(args.directory, args.capture)
    with tempfile.TemporaryDirectory() as tmp:
        record, panel, notices = extend(args.directory, Path(tmp), sessions, routes, receipts)
        result = dict(sessions=len(panel), matched_fields=len(panel)*11*5,
                      warmup_receipts_sha256=digest(receipts), recent_receipts_sha256=digest(record['source_receipts']),
                      earlier_notices=notices, replay=exercise(record, panel, Path(tmp)/'ledger'))
        pinned = json.loads((HERE / 'warmup-result.json').read_bytes())
        require(digest(json.loads((HERE / 'warmup-receipts.json').read_bytes())) ==
                pinned['warmup_receipts_sha256'], 'Pinned receipt manifest changed')
        # A verified reacquisition can have different retrieval times.
        pinned['warmup_receipts_sha256'] = digest(receipts)
        require(result == pinned, 'Warmup result changed')
        print(json.dumps(result, indent=2))
