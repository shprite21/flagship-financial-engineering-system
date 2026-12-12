"""Post-trade attribution from a verified paper ledger and its original feed receipts."""
from collections import defaultdict
from decimal import Decimal

from .models import utc
from .storage import apply_changes


def money(value):
    return Decimal(str(value))


def transaction_costs(record):
    """Positive values are costs. The arrival benchmark is the first eligible bar's opening midpoint."""
    state, rows, feeds = {}, {}, {}
    for event in record['events']:
        body = event['body']
        detail = body['detail']
        bars, quotes, splits = {}, {}, {}
        if body['kind'] != 'bar_and_decision' and not any(c['path'][0] == 'accounts' for c in body['changes']):
            apply_changes(state, body['changes'])
            continue
        if body['kind'] == 'bar_and_decision':
            source_id = detail['input_hash']
            if source_id not in feeds:
                feed = record['inputs'][source_id]
                ends = defaultdict(dict)
                for bar in feed['bars']:
                    ends[bar['end']][bar['symbol']] = bar
                feeds[source_id] = (ends, {(q['symbol'], q['at']): q for q in feed.get('opening_quotes', [])},
                                    {a['id']: a['symbol'] for a in feed['actions'] if a['kind'] in ('split','bonus')})
            ends, quotes, splits = feeds[source_id]
            bars = ends[detail['market_at']]

        before = {}
        for sleeve, account in state.get('accounts', {}).items():
            before[sleeve] = (len(account['fills']), set(account['actions']))
            for order in account['orders']:
                if order['status'] not in ('pending', 'partial') or order['symbol'] not in bars:
                    continue
                bar = bars[order['symbol']]
                row = rows[sleeve, order['id']]
                if (row['arrival_at'] is None and bar['session'] >= order['eligible_session']
                        and (order['tif'] != 'DAY' or bar['session'] == order['eligible_session'])
                        and utc(bar['start']) > utc(order['decision_at']) and utc(bar['start']) >= utc(order['data_end'])):
                    quote = quotes.get((order['symbol'], bar['start']))
                    row.update(arrival_at=bar['start'], arrival_quote=quote, arrival_input=detail['input_hash'])

        apply_changes(state, body['changes'])
        for sleeve, account in state.get('accounts', {}).items():
            prior_fills, prior_actions = before.get(sleeve, (0, set()))
            split_assets = {splits[a] for a in set(account['actions']) - prior_actions if a in splits}
            for order in account['orders']:
                key = (sleeve, order['id'])
                if key not in rows:
                    rows[key] = dict(sleeve=sleeve, order_id=order['id'], symbol=order['symbol'], side=order['side'],
                                     quantity=order['quantity'], decision_at=order['decision_at'], decision_bar=order['data_end'],
                                     decision_price=account['marks'].get(order['symbol']), status='pending', arrival_at=None,
                                     arrival_quote=None, arrival_input=None, terminal_mark=None, terminal_bar=None,
                                     split_at_termination=False, fills=[])
                row = rows[key]
                if row['status'] in ('pending', 'partial') and order['status'] in ('cancelled', 'expired', 'filled'):
                    row.update(terminal_mark=account['marks'].get(order['symbol']), terminal_bar=state.get('last_bar'),
                               split_at_termination=order['symbol'] in split_assets)
                    if row['split_at_termination'] and row['arrival_at'] == bars[order['symbol']]['start']:
                        row.update(arrival_at=None, arrival_quote=None, arrival_input=None)
                row.update(status=order['status'], remaining=order['remaining'])
            for fill in account['fills'][prior_fills:]:
                rows[sleeve, fill['order_id']]['fills'].append(fill)
    result = [price_order(row) for row in rows.values()]
    return dict(currency=record['config']['spec']['currency'], source=record['source'],
                ledger_head=record['events'][-1]['hash'], orders=result)


def price_order(row):
    fills = row['fills']
    count = sum(fill['quantity'] for fill in fills)
    if count + row['remaining'] != row['quantity']:
        raise ValueError('Filled and remaining shares do not reconcile to the original order')
    sign = 1 if row['side'] == 'BUY' else -1
    fees = sum((money(f['fee']) for f in fills), Decimal(0))
    notional = sum((money(f['price']) * f['quantity'] for f in fills), Decimal(0))
    quote = row['arrival_quote']
    midpoint = (money(quote['bid']) + money(quote['ask'])) / 2 if quote else None
    decision = money(row['decision_price']) if row['decision_price'] is not None else None
    move = sign * (notional - count * decision) if decision is not None else None
    delay = sign * count * (midpoint - decision) if midpoint is not None and decision is not None else None
    execution = sign * (notional - count * midpoint) if midpoint is not None else None
    opportunity = None
    if row['remaining'] == 0:
        opportunity = Decimal(0)
    elif (decision is not None and row['terminal_mark'] is not None and row['terminal_bar'] is not None
          and not row['split_at_termination']):
        opportunity = sign * row['remaining'] * (money(row['terminal_mark']) - decision)
    total = move + fees + opportunity if move is not None and opportunity is not None else None
    amounts = dict(filled_price_cost=move, fees=fees, decision_to_arrival=delay, arrival_to_fill=execution,
                   opportunity_cost=opportunity, total_shortfall=total)
    return dict(**row, filled_quantity=count, **{k: float(v) if v is not None else None for k, v in amounts.items()})
