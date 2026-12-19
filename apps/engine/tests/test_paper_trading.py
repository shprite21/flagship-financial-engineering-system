from copy import deepcopy
from datetime import datetime, timedelta, timezone
import sqlite3
import pytest
from paper.models import Deployment, Bar, Session, Action, Feed
from paper import accounting as ac
from paper.service import PaperService


def test_ledger_releases_connections_after_commit_and_rollback(tmp_path):
    from paper.storage import Ledger
    ledger = Ledger(tmp_path)
    with ledger.transaction() as committed:
        committed.execute("CREATE TABLE probe (value INTEGER)")
    with pytest.raises(sqlite3.ProgrammingError):
        committed.execute("SELECT 1")
    with pytest.raises(RuntimeError, match="abort"):
        with ledger.transaction() as aborted:
            aborted.execute("INSERT INTO probe VALUES (1)")
            raise RuntimeError("abort")
    with pytest.raises(sqlite3.ProgrammingError):
        aborted.execute("SELECT 1")
    with ledger.transaction() as reopened:
        assert reopened.execute("SELECT count(*) FROM probe").fetchone()[0] == 0


def config(**changes):
    return Deployment.model_validate({'name': 'Fixture', 'market': 'US', 'currency': 'USD',
        'provider': 'fixture', 'universe': ['A'], 'capital': 1000,
        'commission_bps': 0, 'slippage_bps': 0, 'participation': 1,
        'strategies': [{'name': 'A', 'adapter': 'allocation', 'reference': 'fixture', 'parameters': {'weights': {'A': .5}}}], **changes})


def bar(day=2, **changes):
    return Bar.model_validate({'symbol': 'A', 'session': f'2026-09-{day:02}',
        'start': f'2026-09-{day:02}T13:30:00+00:00', 'end': f'2026-09-{day:02}T20:00:00+00:00',
        'received_at': f'2026-09-{day:02}T20:01:00+00:00',
        'open': 10, 'high': 12, 'low': 9, 'close': 11, 'volume': 10000, **changes})


def session(day=2):
    b = bar(day)
    return Session(date=b.session, open=b.start, close=b.end, settlement=f'2026-09-{day+1:02}T13:30:00+00:00')


def working_account():
    a = ac.account(1000)
    a['marks']['A'] = 10
    return a


def order(a, cfg, **changes):
    ac.submit(a, [{'symbol': 'A', 'side': 'BUY', 'quantity': 10, **changes}], cfg,
              '2026-09-01T20:01:00+00:00', '2026-09-01T20:00:00+00:00', '2026-09-02', 'signal')


def test_midday_receipt_cannot_finance_second_symbols_opening_gap():
    cfg = config(universe=['A', 'B'])
    a = working_account()
    a['marks']['B'] = 10
    a['receivables'].append({'amount': 500, 'pay_at': '2026-09-02T16:00:00+00:00'})
    order(a, cfg, symbol='B', quantity=100)
    for b in [bar(), bar(symbol='B', open=15, high=15)]:
        ac.process_bar(a, b, 1000, session(), cfg, b.received_at, mark_close=False)
    assert a['fills'][0]['quantity'] == 66 and a['cash'] == 10
    ac.settle(a, session().close)
    assert a['cash'] == 510 and not a['receivables']


def test_cash_fees_next_open_and_no_same_bar():
    a, cfg = working_account(), config(commission_bps=10, slippage_bps=10)
    order(a, cfg)
    ac.process_bar(a, bar(1), 1000, session(1), cfg, bar(1).received_at)
    assert not a['fills']
    ac.process_bar(a, bar(), 1000, session(), cfg, bar().received_at)
    expected_price = 10 * 1.001
    assert a['cash'] == pytest.approx(1000 - 10 * expected_price * 1.001)
    assert a['nav'] == pytest.approx(a['cash'] + 110)
    assert a['positions']['A']['quantity'] == 10
    assert ac.reserved(a) == 0


def test_split_cancels_unfilled_first_purchase_and_preserves_other_names():
    cfg=config(universe=["A","B"])
    a=working_account()
    a["marks"]["B"]=10
    ac.submit(a,[dict(symbol=s,side="BUY",quantity=10) for s in cfg.universe],cfg,
              bar(1).received_at,bar(1).end,bar(2).session,"before-split")
    assert not a["positions"] and ac.reserved(a)==200
    split=Action(id="two-for-one",symbol="A",effective_at=bar(2).start,kind="split",amount=2)
    ac.corporate_action(a,split,bar(2))
    ac.corporate_action(a,split,bar(2))
    assert [o["status"] for o in a["orders"]]==["cancelled","pending"]
    assert ac.reserved(a)==100
    ac.process_bar(a,bar(2,open=5,high=6,low=5,close=5),1000,session(2),cfg,bar(2).received_at)
    assert not a["fills"] and a["cash"]==1000


@pytest.mark.parametrize("order_change,cfg_change,reason",[
    ({"symbol":"UNKNOWN"},{},"marked instrument"),
    ({"type":"limit","limit":10},{},"one-minute"),
    ({"quantity":11},{"max_order_notional":100},"notional limit"),
    ({"quantity":100},{},"unreserved cash"),
    ({"quantity":51},{"max_asset_weight":.5},"exposure limits")])
def test_rejected_buy_batch_does_not_leave_partial_reservations(order_change,cfg_change,reason):
    a=working_account()
    before=deepcopy(a)
    first=dict(symbol="A",side="BUY",quantity=1)
    with pytest.raises(ValueError,match=reason):
        ac.submit(a,[first,{**first,**order_change}],config(**cfg_change),bar(1).received_at,bar(1).end,"2026-09-02","batch")
    assert a==before
    with pytest.raises(ValueError,match="targets breach"):
        ac.target_orders(a,{"A":float("nan")},config())


def test_unreached_triggers_and_old_day_order_have_no_fill():
    cfg=config(interval="1m")
    for instruction in [dict(type="limit",limit=1),dict(type="stop",stop=1000)]:
        a=working_account()
        # One share at the high stop can be fully reserved at submission.
        order(a,cfg,quantity=1,**instruction)
        ac.process_bar(a,minute(),1000,session(),cfg,minute().received_at)
        assert not a["fills"] and a["orders"][0]["status"]=="pending"
    a=working_account()
    order(a,cfg,type="stop_limit",limit=12,stop=11)
    for _ in range(2):
        ac.process_bar(a,minute(),1000,session(),cfg,minute().received_at)
    assert not a["fills"]
    ac.process_bar(a,bar(3),1000,session(3),cfg,bar(3).received_at)
    assert a["orders"][0]["status"]=="expired" and ac.reserved(a)==0
    a=working_account()
    order(a,cfg,quantity=1)
    ac.process_bar(a,bar(2,open=1500,high=2000,low=1000,close=1100),1000,session(2),cfg,bar(2).received_at)
    assert not a["fills"] and a["cash"]==1000
    a["cash"]=-1
    with pytest.raises(ValueError,match="invariant"):
        ac.mark(a)


def test_gap_does_not_overdraw_and_day_remainder_expires():
    a, cfg = working_account(), config()
    order(a, cfg, quantity=100)
    b = bar(open=20, high=22, low=19, close=21)
    ac.process_bar(a, b, 1000, session(), cfg, b.received_at)
    assert a['cash'] >= 0
    assert a['positions']['A']['quantity'] == 50
    assert a['orders'][0]['status'] == 'expired'


def test_settlement_and_corporate_actions_reconcile():
    a, cfg = working_account(), config()
    order(a, cfg)
    ac.process_bar(a, bar(), 1000, session(), cfg, bar().received_at)
    dividend = Action(id='d', symbol='A', effective_at=bar(3).start, kind='dividend', amount=2, pay_at=bar(5).start)
    ac.corporate_action(a, dividend, bar(3))
    ac.corporate_action(a, dividend, bar(3))
    assert sum(x['amount'] for x in a['receivables']) == 20
    split = Action(id='s', symbol='A', effective_at=bar(3).start, kind='split', amount=.25)
    ac.corporate_action(a, split, bar(3, open=40, high=44, low=39, close=44))
    assert a['positions']['A']['quantity'] == 2
    assert a['cash'] == 920
    ac.submit(a, [{'symbol':'A','side':'SELL','quantity':2}], cfg, bar(3).received_at, bar(3).end, '2026-09-04', 'sell')
    ac.process_bar(a, bar(4), 1000, session(4), cfg, bar(4).received_at)
    assert a['cash'] == 920
    assert sum(x['amount'] for x in a['unsettled']) == 20
    ac.settle(a, bar(5).start)
    assert a['cash'] == 960
    assert not a['receivables'] and not a['unsettled']


def minute(n=0, **changes):
    start = datetime(2026,9,2,13,30,tzinfo=timezone.utc)+timedelta(minutes=n)
    return bar(start=start.isoformat(),end=(start+timedelta(minutes=1)).isoformat(),received_at=(start+timedelta(minutes=1,seconds=1)).isoformat(),**changes)


def test_limit_partial_fill_and_stop_limit_ambiguity():
    cfg = config(interval='1m', participation=.1)
    a = working_account()
    order(a, cfg, type='limit', limit=9.5, tif='GTC')
    ac.process_bar(a, minute(), 20, session(), cfg, minute().received_at)
    assert a['fills'][0]['quantity'] == 2
    assert a['fills'][0]['price'] <= 9.5
    assert a['orders'][0]['status'] == 'partial'
    b = working_account()
    order(b, cfg, type='stop_limit', stop=11, limit=11.5, tif='GTC')
    ac.process_bar(b, minute(), 1000, session(), cfg, minute().received_at)
    assert not b['fills'] and b['orders'][0]['triggered_at']
    ac.process_bar(b, minute(1), 1000, session(), cfg, minute(1).received_at)
    assert b['fills'][0]['price'] <= 11.5


def test_stop_gaps_and_sell_reservations():
    cfg, a = config(interval='1m'), working_account()
    order(a, cfg, type='stop', stop=11)
    ac.process_bar(a, minute(open=15,high=16,low=14,close=15),1000,session(),cfg,minute().received_at)
    assert a['fills'][0]['price'] == 15
    with pytest.raises(ValueError, match='unreserved holdings'):
        order(a, cfg, side='SELL', quantity=11)


def feed_at(at, last=1):
    return {'provider':'fixture','market':'US','interval':'1d','price_basis':'raw','source':'explicit deterministic test fixture',
            'generated_at':at,'calendar_version':'test-only','rules_version':'test-only',
            'actions_complete_through':'2026-09-10T00:00:00+00:00',
            'sessions':[session(i).model_dump() for i in range(1,8)],
            'bars':[bar(i).model_dump() for i in range(1,last+1)],'actions':[]}


def test_bonus_release_requires_an_observed_matching_grant_and_receipt():
    data = feed_at(bar(3).received_at,3)
    grant = dict(symbol='A', id='grant', kind='bonus', amount=4, effective_at=bar(2).start)
    release = dict(symbol='A', id='release', kind='bonus_release', amount=4, effective_at=bar(3).start,
                   bonus_id='grant', receipt='fixture-confirmation', received_at=bar(2).received_at,
                   account_ref='a'*32+':0', credited_units=20)
    Feed.model_validate(dict(data, actions=[grant,release]))
    for changes in [dict(amount=1),dict(receipt=' '),dict(bonus_id='unknown'),dict(symbol='B'),
                    dict(credited_units=0),dict(credited_units=1.5),dict(credited_units=True),dict(credited_units=None),
                    dict(account_ref=None),dict(account_ref='bad'),dict(account_ref='a'*32+':01'),
                    dict(received_at=None),dict(received_at=bar(3).end),dict(received_at=bar(2).start),
                    dict(effective_at=bar(2).start),dict(effective_at=bar(4).start)]:
        with pytest.raises(ValueError):
            Feed.model_validate(dict(data,actions=[grant,{**release,**changes}]))
    for rows in [[release], [grant,dict(grant,id='extra')], [grant,release,dict(release,id='extra')],
                 [dict(grant,amount=.5)]]:
        with pytest.raises(ValueError):
            Feed.model_validate(dict(data,actions=rows))


@pytest.mark.parametrize('split,bonus,release', [(5,1,True),(2,4,True),(2,4,False)])
def test_split_and_bonus_keep_unsellable_exposure_until_release(tmp_path, split, bonus, release):
    clock = [bar(1).received_at]
    data = [feed_at(clock[0])]
    def restart():
        return PaperService(tmp_path, lambda cfg:data[0], lambda:clock[0])
    paper = restart()
    key = paper.create(config(provider='fixture'))['id']
    paper.control(key, 'activate')
    actions = [dict(symbol='A', id='grant', kind='bonus', amount=bonus, effective_at=bar(4).start),
               dict(symbol='A', id='split', kind='split', amount=split, effective_at=bar(4).start)]
    def advance(day):
        clock[0] = bar(day).received_at
        data[0] = feed_at(clock[0], day)
        data[0]['sessions'].extend([session(8).model_dump(),session(9).model_dump()])
        data[0]['actions'] = actions if day >= 4 else []
        for b in data[0]['bars'][3:]:
            b.update(open=1.1, low=1, high=1.2, close=1.1)
        paper.process(key)
        return paper.get(key)['accounts']['0']
    advance(2)
    prior = advance(3)
    held = prior['positions']['A']['quantity']
    assert held == 45
    locked = advance(4)
    p = locked['positions']['A']
    assert p['quantity'] == 450 and ac.sellable(p) == held * split
    assert locked['nav'] == pytest.approx(prior['nav'])
    assert locked['cash'] == prior['cash'] and p['cost'] == prior['positions']['A']['cost']
    assert locked['fills'] == prior['fills']
    if not release:
        paper = restart()
        after = advance(5)['positions']['A']
        assert after['quantity'] == 474 and ac.sellable(after) == 114
        assert after['locked_bonus'] == p['locked_bonus'] == 360
        paper.control(key,'pause')
        assert paper.ledger.export(key)['state']['accounts']['0']['positions']['A']['locked_bonus'] == 360
        return
    paper.control(key,'liquidate')
    assert ac.pending(paper.get(key)['accounts']['0'])[0]['quantity'] == held * split
    paper = restart()
    remaining = advance(5)
    assert remaining['positions']['A']['quantity'] == held*split*bonus
    assert not ac.target_orders(remaining, {}, config())
    with pytest.raises(ValueError, match='unreserved holdings'):
        ac.submit(remaining,[dict(symbol='A',side='SELL',quantity=1)],config(),clock[0],bar(5).end,bar(6).session,'invalid')
    total = held*split*bonus
    credit = dict(symbol='A', id='release', kind='bonus_release', amount=bonus, bonus_id='grant',
                  account_ref=key+':0', credited_units=total, receipt='fixture-credit-confirmation',
                  received_at=bar(5).received_at, effective_at=bar(5).received_at)
    actions.append(dict(credit, id='other', receipt='foreign-credit', account_ref='b'*32+':0'))
    actions.append(dict(credit, received_at=bar(5).start, effective_at=bar(5).start))
    with pytest.raises(ValueError, match='historical corporate actions changed'):
        advance(6)
    actions[-1] = dict(credit, account_ref=key+':1')
    with pytest.raises(ValueError, match='Unknown paper account'):
        advance(6)
    actions[-1] = dict(credit, credited_units=total+1)
    with pytest.raises(ValueError, match='exceeds'):
        advance(6)
    assert paper.get(key)['accounts']['0'] == remaining
    first = 100 if bonus == 4 else total
    actions[-1] = dict(credit, credited_units=first)
    released = advance(6)
    assert ac.sellable(released['positions']['A']) == first
    assert 'other' not in released['actions']
    assert ac.pending(released)[0]['quantity'] == first
    assert released['cash'] == pytest.approx(remaining['cash']+held*split*1.1)
    if first < total:
        paper = restart()
        actions.append(dict(credit, id='second', receipt='second-credit', credited_units=total-first+1,
                            received_at=bar(6).received_at, effective_at=bar(6).received_at))
        with pytest.raises(ValueError, match='exceeds'):
            advance(7)
        assert paper.get(key)['accounts']['0'] == released
        actions[-1]['credited_units'] -= 1
        second = advance(7)
        assert second['positions']['A']['quantity'] == total-first
        assert ac.pending(second)[0]['quantity'] == total-first
        final = advance(8)
    else:
        final = advance(7)
    assert final['positions']['A']['quantity'] == 0
    assert final['nav'] == pytest.approx(prior['nav'])
    exported = paper.ledger.export(key)
    assert exported['state']['accounts']['0'] == final
    assert {act['receipt'] for src in exported['inputs'].values() for act in src.get('actions', [])
            if act['kind'] == 'bonus_release'} == ({'fixture-credit-confirmation','second-credit'}
                                                  if first < total else {'fixture-credit-confirmation'})


def test_credit_isolated_to_one_funded_sleeve(tmp_path):
    clock = [bar(1).received_at]
    data = [feed_at(clock[0])]
    paper = PaperService(tmp_path, lambda cfg:data[0], lambda:clock[0])
    strategies = [dict(name=name, adapter='allocation', reference=name, budget=.5, parameters={'weights':{'A':.5}})
                  for name in ('left','right')]
    key = paper.create(config(mode='funded', strategies=strategies, capital=2000))['id']
    paper.control(key,'activate')
    for day in range(2,6):
        clock[0] = bar(day).received_at
        data[0] = feed_at(clock[0],day)
        if day >= 4:
            data[0]['actions'].append(dict(id='grant', symbol='A', kind='bonus', amount=1, effective_at=bar(4).start))
            for b in data[0]['bars'][3:]:
                b.update(open=5.5, high=6, low=5, close=5.5)
        if day == 5:
            data[0]['actions'].append(dict(id='credit', symbol='A', kind='bonus_release', amount=1, bonus_id='grant',
                                          received_at=bar(4).received_at, effective_at=bar(5).start,
                                          account_ref=key+':1', credited_units=17, receipt='right-credit'))
        paper.process(key)
    left,right = (paper.get(key)['accounts'][i] for i in ('0','1'))
    assert left['nav'] == right['nav']
    assert left['positions']['A']['locked_bonus'] == 45
    assert right['positions']['A']['locked_bonus'] == 28
    assert 'credit' in right['actions'] and 'credit' not in left['actions']


def test_weight_monitor_waits_for_execution_and_preserves_prior_target(tmp_path, monkeypatch):
    from paper import api
    import paper.service as runner
    clock = [bar(1).received_at]
    source = [feed_at(clock[0])]
    service = PaperService(tmp_path, lambda cfg: source[0], lambda: clock[0])
    monkeypatch.setattr(api, 'service', lambda: service)
    monkeypatch.setattr(runner, 'targets', lambda spec, history, actions, account:
                        {'A': .5} if len(history['A']) == 2 else {})
    key = service.create(config())['id']
    service.control(key, 'activate')

    def advance(day):
        clock[0] = bar(day).received_at
        source[0] = feed_at(clock[0], day)
        service.process(key)
        return api.evidence(key)

    first = advance(2)
    assert first['observations'] == 1 and first['matched_weight_observations'] == 0
    assert first['mean_absolute_weight_deviation'] is None
    second = advance(3)
    row = second['latest_weight_comparison']
    assert row['targets'] == {'A': .5} and service.get(key)['accounts']['0']['targets'] == {}
    assert row['decision_at'] == bar(2).received_at < row['opened_at'] == bar(3).start
    assert row['marked_at'] == bar(3).end
    # The day-2 order buys floor(500/11) at the next open of 10, marked at 11.
    error = abs(45 * 11 / (1000 - 450 + 495) - .5)
    assert second['mean_absolute_weight_deviation'] == pytest.approx(error)
    third = advance(4)
    assert third['matched_weight_observations'] == 2
    assert third['latest_weight_comparison']['targets'] == {'A': 0}
    assert third['mean_absolute_weight_deviation'] == pytest.approx(error / 2)
    service.control(key, 'pause')
    assert advance(5)['matched_weight_observations'] == 2
    service.control(key, 'resume')
    assert advance(6)['matched_weight_observations'] == 2
    assert api.export(key)['monitoring'] == api.export(key)['monitoring']


@pytest.mark.parametrize('with_quote',[True,False])
def test_shortfall_replays_partial_buy_sell_and_missing_arrival(tmp_path,with_quote):
    from paper.shortfall import transaction_costs
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda _:source[0],lambda:clock[0])
    cfg=config(commission_bps=10,slippage_bps=10,participation=.001)
    key=service.create(cfg)['id']
    service.control(key,'activate')
    assert transaction_costs(service.ledger.export(key))['orders']==[]
    def advance(day):
        clock[0]=bar(day).received_at
        source[0]=feed_at(clock[0],day)
        if with_quote and day>=3:
            source[0]['opening_quotes']=[dict(symbol='A',at=bar(3).start,received_at=bar(3).received_at,
                                               bid=10.2,ask=10.4,source='Explicit test fixture')]
        service.process(key)
    advance(2)
    pending=transaction_costs(service.ledger.export(key))['orders'][0]
    assert pending['total_shortfall'] is None and pending['arrival_at'] is None
    advance(3)
    service.control(key,'liquidate')
    advance(4)
    report=transaction_costs(service.ledger.export(key))['orders']
    buy=report[0]
    assert buy['decision_price']==11 and buy['quantity']==45 and buy['filled_quantity']==10
    assert buy['status']=='expired' and buy['remaining']==35
    assert buy['terminal_bar']==bar(3).end and buy['opportunity_cost']==0
    assert buy['fees']==pytest.approx(.1001) and buy['filled_price_cost']==pytest.approx(-9.9)
    assert buy['total_shortfall']==pytest.approx(-9.7999)
    if with_quote:
        assert buy['decision_to_arrival']==pytest.approx(-7) and buy['arrival_to_fill']==pytest.approx(-2.9)
        assert buy['arrival_quote']['received_at']==bar(3).received_at
    else:
        assert buy['arrival_quote'] is None and buy['decision_to_arrival'] is None and buy['arrival_to_fill'] is None
    sell=next(r for r in report if r['side']=='SELL')
    assert sell['filled_quantity']==10 and sell['decision_price']==11
    assert sell['total_shortfall']==pytest.approx(10.1999)
    assert sell['arrival_quote'] is None
    restarted=PaperService(tmp_path,lambda _:source[0],lambda:clock[0])
    assert transaction_costs(restarted.ledger.export(key))['orders']==report
    restarted.control(key,'stop')


def test_quote_contract_and_opportunity_at_termination(tmp_path):
    from paper.shortfall import transaction_costs
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    base={'symbol':'A','at':bar(1).start,'received_at':clock[0],'bid':10,'ask':11,'source':'Test fixture'}
    for changes in [{'ask':9},{'at':bar(1).end},{'received_at':bar(2).end},{'symbol':'B'}]:
        with pytest.raises(ValueError):
            Feed.model_validate(dict(source[0],opening_quotes=[dict(base,**changes)]))
    with pytest.raises(ValueError):
        Feed.model_validate(dict(source[0],opening_quotes=[base,base]))
    for split in (False,True):
        clock[0]=bar(1).received_at
        source[0]=feed_at(clock[0])
        service=PaperService(tmp_path/str(split),lambda _:source[0],lambda:clock[0])
        key=service.create(config(participation=.001))['id']
        service.control(key,'activate')
        for day in (2,3):
            clock[0]=bar(day).received_at
            source[0]=feed_at(clock[0],day)
            if day==3:
                source[0]['bars'][-1]=bar(3,open=13,high=14,low=12,close=14).model_dump()
                if split:
                    source[0]['actions']=[dict(id='split',symbol='A',effective_at=bar(3).start,kind='split',amount=2)]
            service.process(key)
        row=transaction_costs(service.ledger.export(key))['orders'][0]
        if split:
            assert row['status']=='cancelled' and row['split_at_termination'] and row['total_shortfall'] is None
        else:
            assert row['opportunity_cost']==105 and row['total_shortfall']==125


def test_partial_gtc_order_keeps_first_opening_midpoint_across_fills(tmp_path):
    from paper.shortfall import price_order,transaction_costs
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda _:source[0],lambda:clock[0])
    cfg=config(participation=.001)
    key=service.create(cfg)['id']
    service.control(key,'activate')
    clock[0]=bar(2).received_at
    source[0]=feed_at(clock[0],2)
    service.process(key)
    service.control(key,'pause')
    with service.ledger.transaction() as db:
        _,state=service.ledger.read(db,key)
        ac.submit(state['accounts']['0'],[dict(symbol='A',side='BUY',quantity=15,tif='GTC')],
                  cfg,clock[0],bar(2).end,bar(3).session,'fixture-gtc')
        service.ledger.append(db,key,'fixture-gtc','fixture_order',clock[0],state)
    clock[0]=bar(4).received_at
    source[0]=feed_at(clock[0],4)
    source[0]['bars'][-1]=bar(4,open=12).model_dump()
    source[0]['opening_quotes']=[dict(symbol='A',at=bar(day).start,received_at=bar(day).received_at,
                                      bid=mid-.1,ask=mid+.1,source='Explicit test fixture') for day,mid in [(3,10.3),(4,12.3)]]
    service.process(key)
    row=transaction_costs(service.ledger.export(key))['orders'][-1]
    assert [f['quantity'] for f in row['fills']]==[10,5]
    assert row['arrival_at']==bar(3).start and row['total_shortfall']==pytest.approx(-5)
    assert row['decision_to_arrival']==pytest.approx(-10.5) and row['arrival_to_fill']==pytest.approx(5.5)
    with pytest.raises(ValueError,match='remaining shares'):
        price_order(dict(row,remaining=1))


def test_forward_runner_restart_dedup_and_immutable_export(tmp_path):
    clock = ['2026-09-01T20:02:00+00:00']
    data = [feed_at(clock[0])]
    service = PaperService(tmp_path, lambda cfg:data[0], lambda:clock[0])
    key = service.create(config())['id']
    assert service.readiness(key)['ready']
    service.control(key,'activate')
    clock[0] = '2026-09-02T20:02:00+00:00'; data[0] = feed_at(clock[0],2)
    service.process(key)
    assert not service.get(key)['accounts']['0']['fills']
    assert service.get(key)['accounts']['0']['orders']
    clock[0] = '2026-09-03T20:02:00+00:00'; data[0] = feed_at(clock[0],3)
    restarted = PaperService(tmp_path, lambda cfg:data[0], lambda:clock[0])
    restarted.process(key)
    first = restarted.get(key)['accounts']['0']
    restarted.process(key)
    assert restarted.get(key)['accounts']['0'] == first
    assert len(first['fills']) == 1
    assert restarted.ledger.export(key)['state']['accounts']['0'] == first
    with pytest.raises(sqlite3.IntegrityError):
        with restarted.ledger.transaction() as db: db.execute('DELETE FROM events')


def test_readiness_and_recovery_from_bad_feed_on_tick(tmp_path,monkeypatch):
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda cfg:source[0],lambda:clock[0])
    key=service.create(config())["id"]
    service.process(key)
    service.tick()
    for changes,reason in [
        ({"provider":"incorrect"},"does not match"),
        ({"bars":[]},"no completed raw bars"),
        ({"generated_at":bar(1).start},"stale"),
        ({"bars":[bar(2).model_dump()]},"future receipt"),
        ({"actions_complete_through":bar(1).start},"coverage is stale"),
    ]:
        source[0]={**feed_at(clock[0]),**changes}
        assert any(reason in msg for msg in service.readiness(key)["blockers"])
    source[0]=feed_at(clock[0])
    service.control(key,"activate")
    with pytest.raises(ValueError,match="transition"):
        service.control(key,"activate")
    source[0]["rules_version"]="revised"
    service.tick()
    first=service.ledger.export(key)
    assert any("version changed" in e for e in first["state"]["exceptions"])
    service.tick()
    assert len(first["events"])==len(service.ledger.export(key)["events"])
    source[0]=feed_at(clock[0])
    service.tick()
    assert not service.get(key)["exceptions"]
    service.control(key,"pause")
    source[0]["rules_version"]="different"
    with pytest.raises(ValueError,match="changed"):
        service.control(key,"resume")
    source[0]=feed_at(clock[0])
    service.control(key,"resume")
    monkeypatch.setattr(service,"identity","changed")
    assert not service.readiness(key)["ready"]
    with pytest.raises(ValueError,match="Engine source changed"):
        service.create(config())
    with pytest.raises(ValueError,match="engine changed"):
        service.process(key)
    with pytest.raises(ValueError,match="Unknown paper control"):
        service.control(key,"unsupported")


def test_drawdown_pause_and_liquidation_reconcile_after_restart(tmp_path):
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    def start():
        return PaperService(tmp_path,lambda cfg:source[0],lambda:clock[0])
    service=start()
    key=service.create(config(drawdown_limit=.08))["id"]
    service.control(key,"activate")
    for day in (2,3,4):
        clock[0]=bar(day).received_at
        source[0]=feed_at(clock[0],day)
        if day==4:
            source[0]["bars"][-1]=bar(4,open=5,high=6,low=4,close=5).model_dump()
        service.process(key)
        if day==2:
            working=ac.pending(service.get(key)["accounts"]["0"])
            assert working
    stopped=service.get(key)
    assert stopped["status"]=="paused" and "Drawdown" in stopped["halt_reason"]
    held=stopped["accounts"]["0"]["positions"]["A"]["quantity"]
    assert held>0 and not ac.pending(stopped["accounts"]["0"])
    service.control(key,"liquidate")
    assert ac.pending(service.get(key)["accounts"]["0"])[0]["quantity"]==held
    clock[0]=bar(5).received_at
    source[0]=feed_at(clock[0],5)
    source[0]["bars"][-2]=bar(4,open=5,high=6,low=4,close=5).model_dump()
    source[0]["bars"][-1]=bar(5,open=5,high=6,low=4,close=5).model_dump()
    service=start()
    service.process(key)
    result=service.get(key)
    assert result["status"]=="paused" and not result["liquidating"]
    a=result["accounts"]["0"]
    assert not a["positions"]["A"]["quantity"]
    assert a["nav"]==pytest.approx(a["cash"]+sum(i["amount"] for i in a["unsettled"]))
    with pytest.raises(ValueError,match="not found"):
        service.cancel_order(key,"unknown")


def test_incomplete_session_and_stale_action_file_recover_without_early_fills(tmp_path):
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    def two_assets(day):
        feed=feed_at(clock[0],day)
        feed["bars"] += [dict(b,symbol="B") for b in feed["bars"]]
        return feed
    source[0]=two_assets(1)
    service=PaperService(tmp_path,lambda _:source[0],lambda:clock[0])
    key=service.create(config(universe=["A","B"]))["id"]
    with pytest.raises(ValueError,match="active or paused"):
        service.control(key,"liquidate")
    service.control(key,"activate")
    clock[0]=bar(2).received_at
    source[0]=two_assets(2)
    source[0]["bars"].pop()
    service.process(key)
    assert "Incomplete instrument coverage" in service.get(key)["exceptions"][0]
    assert service.get(key)["last_bar"] is None
    source[0]=two_assets(2)
    source[0]["actions_complete_through"]=bar(2).start
    service.process(key)
    assert "actions are incomplete" in service.get(key)["exceptions"][0]
    source[0]=two_assets(2)
    source[0]["actions"]=[dict(id="symbolB",symbol="B",kind="dividend",amount=1,effective_at=bar(2).start)]
    service.process(key)
    account=service.get(key)["accounts"]["0"]
    assert not account["fills"] and len(ac.pending(account))==1
    order_id=ac.pending(account)[0]["id"]
    service.cancel_order(key,order_id)
    assert not ac.pending(service.get(key)["accounts"]["0"])
    source[0]["sessions"]=source[0]["sessions"][:2]
    with pytest.raises(ValueError,match="future session"):
        service.control(key,"liquidate")
    assert not service.readiness(key)["ready"]


@pytest.mark.parametrize("schedule",["weekly","monthly"])
def test_calendar_boundary_is_required_for_scheduled_targets(tmp_path,schedule):
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda _:source[0],lambda:clock[0])
    key=service.create(config(rebalance=schedule))["id"]
    service.control(key,"activate")
    clock[0]=bar(2).received_at
    source[0]=feed_at(clock[0],2)
    service.process(key)
    assert service.get(key)["last_decision"] is None
    # Synthetic exchange calendar with a closure through the following month.
    future=Session(date="2026-10-01",open="2026-10-01T13:30Z",close="2026-10-01T20:00Z",settlement="2026-10-02T13:30Z")
    clock[0]=bar(3).received_at
    source[0]=feed_at(clock[0],3)
    source[0]["sessions"]=source[0]["sessions"][:3]+[future.model_dump()]
    service.process(key)
    orders=ac.pending(service.get(key)["accounts"]["0"])
    assert orders and all(order["eligible_session"]=="2026-10-01" for order in orders)


def test_readiness_checks_output_and_isolated_worker_identity(tmp_path,monkeypatch):
    from paper import worker
    clock=[bar(1).received_at]
    source=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda _:source[0],lambda:clock[0])
    def ready(strategy,**changes):
        key=service.create(config(strategies=[strategy],**changes))["id"]
        return service.readiness(key)
    fixed=dict(name="Invalid output",adapter="allocation",reference="fixture",parameters={"weights":{"A":.5}})
    issue=ready(dict(fixed,output="orders"),mode="combined")["blockers"]
    assert any("Combined allocation" in msg for msg in issue) and any("produces targets" in msg for msg in issue)
    assert any("negative" in msg for msg in ready(dict(fixed,parameters={"weights":{"A":-.2}}))["blockers"])
    # The host image availability response is a fixture. No image or worker code executes.
    monkeypatch.setattr(worker,"image_for",lambda _:("docker","fixture-image","fixture"))
    monkeypatch.setattr(worker,"validate_files",lambda _:None)
    custom=dict(name="Isolated test",adapter="custom_python",reference="fixture",parameters={"worker_image":"old"})
    assert any("differs" in msg for msg in ready(custom)["blockers"])
    assert ready(dict(custom,parameters={"worker_image":"fixture-image"}))["ready"]
    clock[0]="2026-09-01T12:00:00+00:00"
    source[0]={**feed_at(clock[0]),"bars":[]}
    assert not ready(fixed)["ready"]


def test_missed_decisions_no_backfill_funded_totals_and_pause(tmp_path):
    clock = ['2026-09-01T20:02:00+00:00']; data=[feed_at(clock[0])]
    strategies=[{'name':s,'adapter':'allocation','reference':s,'parameters':{'weights':{'A':.5}},'budget':.5} for s in ['one','two']]
    service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=service.create(config(mode='funded',strategies=strategies))['id']
    service.control(key,'activate')
    clock[0]='2026-09-03T20:02:00+00:00'; data[0]=feed_at(clock[0],3)
    service.process(key)
    state=service.get(key)
    assert any('Missed decision' in x for x in state['exceptions'])
    assert state['nav']==sum(a['nav'] for a in state['accounts'].values())==1000
    assert all(len(a['orders'])==1 for a in state['accounts'].values())
    service.control(key,'pause')
    assert all(not ac.pending(a) for a in service.get(key)['accounts'].values())
    service.control(key,'stop')
    assert service.get(key)['status']=='stopped'


def test_feed_future_and_calendar_guards():
    raw=feed_at('2026-09-01T20:02:00+00:00')
    raw['bars'][0]['start']='2026-09-01T12:00:00+00:00'
    with pytest.raises(ValueError,match='session'): Feed.model_validate(raw)
    with pytest.raises(ValueError,match='separate'): config(currency='INR')


def test_custom_activation_blocked_and_frozen_config(tmp_path):
    service=PaperService(tmp_path,lambda cfg:feed_at('2026-09-01T20:02:00+00:00'),lambda:'2026-09-01T20:02:00+00:00')
    cfg=config(strategies=[{'name':'custom','adapter':'custom_python','reference':'version','parameters':{}}])
    key=service.create(cfg)['id']; cfg.name='Edited'
    assert service.get(key)['config']['spec']['name']=='Fixture'
    with pytest.raises(ValueError,match='isolated'): service.control(key,'activate')


def test_future_data_cannot_change_terminal_signal():
    from paper.models import StrategySpec
    from paper.strategies import terminal
    spec=StrategySpec(name='trend',adapter='terminal',reference='f',parameters={'symbol':'A','kind':'Time-series momentum','lookback':2,'slow':3,'allocation':.5})
    history={'A':[bar(i,close=10+i,high=20) for i in range(1,5)]}
    past={'A':history['A'][:3]}
    before=terminal(spec,past,[],False)
    history['A'][3]=bar(4,close=999,high=1000)
    assert terminal(spec,past,[],False)==before


def test_explicit_calendar_missing_sessions_and_revised_history_block(tmp_path):
    clock=['2026-09-01T20:02:00+00:00']; data=[feed_at(clock[0])]
    s=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=s.create(config())['id'];s.control(key,'activate')
    clock[0]='2026-09-03T20:02:00+00:00';data[0]=feed_at(clock[0],3)
    data[0]['bars']=[b for b in data[0]['bars'] if b['session']!='2026-09-02']
    s.process(key)
    assert 'Missing exchange session' in s.get(key)['exceptions'][0]
    assert not s.get(key)['accounts']['0']['orders']
    data[0]=feed_at(clock[0],3);s.process(key)
    data[0]['bars'][0]['close']=10.5
    with pytest.raises(ValueError,match='revised'):s.process(key)


def test_activation_pins_the_checked_feed_and_warmup_across_restart(tmp_path):
    clock = [bar(1).received_at]
    original = feed_at(clock[0])
    switched = {**original, 'source': 'Different security mapping under the same provider'}
    calls = []
    def changing_source(cfg):
        calls.append(cfg.provider)
        return original if len(calls) == 1 else switched
    service = PaperService(tmp_path, changing_source, lambda:clock[0])
    key = service.create(config())['id']
    active = service.control(key, 'activate')
    assert calls == ['fixture']
    assert active['feed_source'] == original['source']
    exported = service.ledger.export(key)
    event = exported['events'][-1]['body']
    assert exported['inputs'][event['detail']['input_hash']] == Feed.model_validate(original).model_dump()
    clock[0] = bar(2).received_at
    envelope = feed_at(clock[0], 2)
    envelope['source'] = switched['source']
    restarted = PaperService(tmp_path, lambda _:envelope, lambda:clock[0])
    with pytest.raises(ValueError, match='source changed'):
        restarted.process(key)
    with pytest.raises(ValueError, match='source changed'):
        restarted.control(key, 'liquidate')
    assert restarted.ledger.export(key)['events'] == exported['events']
    restarted.control(key, 'pause')
    assert not restarted.readiness(key)['ready']
    with pytest.raises(ValueError, match='source changed'):
        restarted.control(key, 'resume')
    envelope['source'] = original['source']
    envelope['bars'][0]['close'] = 10.5
    assert not restarted.readiness(key)['ready']
    with pytest.raises(ValueError, match='revised'):
        restarted.control(key, 'resume')
    envelope['bars'][0] = original['bars'][0]
    assert restarted.control(key, 'resume')['status'] == 'active'
    snapshot = restarted.ledger.export(key)
    assert snapshot['inputs'][snapshot['events'][-1]['body']['detail']['input_hash']]['source'] == original['source']


def test_fyers_restart_requires_consumed_warmup_and_recovers(tmp_path):
    clock = [bar(1).received_at]
    def envelope(day):
        feed = feed_at(clock[0], day)
        feed.update(provider='fyers', source='Synthetic FYERS contract fixture', market='IN')
        for row in feed['bars']:
            row['symbol'] = 'A.NS'
        return feed
    current = [envelope(1)]
    cfg = config(provider='fyers', market='IN', currency='INR', universe=['A.NS'],
                 strategies=[{'name':'test', 'adapter':'allocation', 'reference':'fixture',
                              'parameters':{'weights':{'A.NS':.5}}}])
    service = PaperService(tmp_path, lambda _:current[0], lambda:clock[0])
    key = service.create(cfg)['id']
    service.control(key, 'activate')
    clock[0] = bar(2).received_at
    current[0] = envelope(2)
    current[0]['bars'].pop(0)
    restarted = PaperService(tmp_path, lambda _:current[0], lambda:clock[0])
    restarted.tick()
    assert 'omitted previously consumed' in restarted.get(key)['exceptions'][0]
    assert restarted.get(key)['last_bar'] is None
    current[0] = envelope(2)
    dividend = dict(id='fixture-dividend', symbol='A.NS', kind='dividend', amount=1, effective_at=bar(2).start)
    current[0]['actions'] = [{**dividend, 'effective_at':bar(1).start}]
    with pytest.raises(ValueError, match='historical corporate actions changed'):
        restarted.process(key)
    current[0]['actions'] = [dividend]
    restarted.tick()
    assert restarted.get(key)['last_bar'] == bar(2).end
    assert len(ac.pending(restarted.get(key)['accounts']['0'])) == 1
    expected = restarted.ledger.export(key)['events']
    for altered in ([], [{**dividend, 'amount':2}]):
        current[0]['actions'] = altered
        with pytest.raises(ValueError, match='historical corporate actions changed'):
            restarted.process(key)
        assert restarted.ledger.export(key)['events'] == expected


def test_paused_account_keeps_corporate_actions_through_resume(tmp_path):
    clock=['2026-09-01T20:02:00+00:00'];data=[feed_at(clock[0])]
    s=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=s.create(config())['id'];s.control(key,'activate')
    for day in (2,3):
        clock[0]=f'2026-09-{day:02}T20:02:00+00:00';data[0]=feed_at(clock[0],day);s.process(key)
    held=s.get(key)['accounts']['0']['positions']['A']['quantity']
    s.control(key,'pause')
    clock[0]='2026-09-04T20:02:00+00:00';data[0]=feed_at(clock[0],4)
    data[0]['actions']=[{'id':'div','symbol':'A','effective_at':bar(4).start,'kind':'dividend','amount':1}]
    s.control(key,'resume');s.process(key)
    assert sum(x['amount'] for x in s.get(key)['accounts']['0']['receivables'])==held


def test_gross_risk_target_clips_buys_without_spending_unsettled_proceeds():
    a=working_account();cfg=config(max_gross=.8)
    a['cash']=100;a['positions']['A']={'quantity':90,'cost':900}
    ac.mark(a)
    intents=ac.target_orders(a,{'A':.8},cfg)
    assert intents==[{'symbol':'A','side':'SELL','quantity':10}]
    ac.submit(a,intents,cfg,bar(1).received_at,bar(1).end,'2026-09-02','rebalance')
    assert a['cash']==100


def test_multi_instrument_open_fill_does_not_see_same_bar_close():
    cfg=config(universe=['A','B'])
    a=working_account();a['marks']['B']=10
    ac.submit(a,[{'symbol':'A','side':'BUY','quantity':50},{'symbol':'B','side':'BUY','quantity':50}],cfg,bar(1).received_at,bar(1).end,'2026-09-02','multi')
    ac.process_bar(a,bar(close=100,high=100),1000,session(),cfg,bar().received_at,mark_close=False)
    ac.process_bar(a,bar(symbol='B'),1000,session(),cfg,bar().received_at,mark_close=False)
    assert a['marks']=={'A':10,'B':10}
    assert a['positions']['A']['quantity']==a['positions']['B']['quantity']==50
    assert a['cash']==0


def test_api_activation_controls_export_and_separate_evidence(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from flagship_api import app
    from paper import api
    clock=['2026-09-01T20:02:00+00:00'];data=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    monkeypatch.setattr(api,'_service',service)
    monkeypatch.setenv('Q_ENGINE_TOKEN','test-paper-token')
    client=TestClient(app,headers={'x-q-engine-token':'test-paper-token'})
    assert TestClient(app).get('/api/paper/deployments').status_code==403
    response=client.post('/api/paper/deployments',json=config().model_dump())
    assert response.status_code==201,response.text
    key=response.json()['id']
    assert client.post(f'/api/paper/deployments/{key}/control',json={'action':'activate'}).status_code==200
    clock[0]='2026-09-02T20:02:00+00:00';data[0]=feed_at(clock[0],2);service.process(key)
    exported=client.get(f'/api/paper/deployments/{key}/export')
    assert exported.status_code==200 and exported.json()['inputs']
    costs=client.get(f'/api/paper/deployments/{key}/transaction-costs')
    assert costs.status_code==200 and costs.json()==exported.json()['transaction_costs']
    assert costs.json()['orders'][0]['status']=='pending'
    evidence=client.get(f'/api/paper/deployments/{key}/evidence').json()
    assert evidence['source']=='q_automated_simulation' and evidence['broker_verified'] is False
    assert evidence['observations']==1
    assert evidence['mean_cost_drift_bps'] is None
    orders=client.get(f'/api/paper/deployments/{key}/orders').json()['orders']
    assert client.post(f'/api/paper/deployments/{key}/cancel-order',json={'order_id':orders[0]['id']}).status_code==200
    assert service.get(key)['accounts']['0']['orders'][0]['status']=='cancelled'


def test_custom_worker_source_paths_and_pinned_images(monkeypatch):
    from paper.worker import validate_files,image_for
    from paper.models import StrategySpec
    spec=StrategySpec(name='custom',adapter='custom_python',reference='x',parameters={'snapshot':{'files':{'paper_adapter.py':'def decide(context): return {"targets": {}}','../escape.py':'bad'}}})
    with pytest.raises(ValueError,match='path'): validate_files(spec)
    monkeypatch.delenv('Q_PAPER_PYTHON_IMAGE',raising=False)
    with pytest.raises(ValueError,match='pinned'): image_for('custom_python')


def test_funded_sleeves_share_instrument_liquidity_cap(tmp_path):
    clock=['2026-09-01T20:02:00+00:00'];data=[feed_at(clock[0])]
    data[0]['bars'][0]['volume']=100
    strategies=[{'name':s,'adapter':'allocation','reference':s,'parameters':{'weights':{'A':.5}},'budget':.5} for s in ['one','two']]
    service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=service.create(config(mode='funded',strategies=strategies,participation=.1))['id']
    service.control(key,'activate')
    for day in (2,3):
        clock[0]=f'2026-09-{day:02}T20:02:00+00:00';data[0]=feed_at(clock[0],day)
        for b in data[0]['bars']: b['volume']=100
        service.process(key)
    state=service.get(key)
    assert sum(f['quantity'] for a in state['accounts'].values() for f in a['fills'])==10
    assert all(a['cash']>=0 for a in state['accounts'].values())
    assert state['nav']==sum(ac.value(a) for a in state['accounts'].values())


def test_combined_allocation_uses_one_account_with_weighted_targets(tmp_path):
    clock=['2026-09-01T20:02:00+00:00'];data=[feed_at(clock[0])]
    def include_b():
        data[0]['bars'] += [{**b,'symbol':'B'} for b in data[0]['bars']]
    include_b()
    specs=[{'name':s,'adapter':'allocation','reference':s,'parameters':{'weights':{s:w}},'budget':.5} for s,w in [('A',.8),('B',.6)]]
    service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=service.create(config(mode='combined',universe=['A','B'],strategies=specs))['id'];service.control(key,'activate')
    clock[0]='2026-09-02T20:02:00+00:00';data[0]=feed_at(clock[0],2);include_b();service.process(key)
    account=service.get(key)['accounts']
    assert list(account)==['0']
    assert account['0']['targets']=={'A':.4,'B':.3}
    assert ac.reserved(account['0'])<=account['0']['cash']


def test_one_missing_minute_blocks_progression(tmp_path):
    clock=['2026-09-01T20:02:00+00:00'];data=[feed_at(clock[0])]
    data[0]['interval']='1m'
    data[0]['bars']=[bar(1,start='2026-09-01T19:59:00+00:00').model_dump()]
    service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=service.create(config(interval='1m',rebalance='every_bar'))['id'];service.control(key,'activate')
    clock[0]='2026-09-02T13:34:00+00:00'
    data[0]['generated_at']=clock[0]
    data[0]['bars'] += [minute(0).model_dump(),minute(2).model_dump()]
    service.process(key)
    state=service.get(key)
    assert state['last_bar']==minute(0).end
    assert 'Missing minute bars' in state['exceptions'][-1]


def test_signal_failure_preserves_fills_then_pauses(tmp_path,monkeypatch):
    clock=['2026-09-01T20:02:00+00:00'];data=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=service.create(config())['id'];service.control(key,'activate')
    clock[0]='2026-09-02T20:02:00+00:00';data[0]=feed_at(clock[0],2);service.process(key)
    def broken(*args): raise ValueError('Fixture strategy failed')
    monkeypatch.setattr('paper.service.targets',broken)
    clock[0]='2026-09-03T20:02:00+00:00';data[0]=feed_at(clock[0],3);service.process(key)
    state=service.get(key)
    assert state['status']=='paused'
    assert len(state['accounts']['0']['fills'])==1
    assert 'Fixture strategy failed' in state['halt_reason']
    assert service.ledger.export(key)['state']['status']=='paused'


def test_background_runner_processes_without_browser_and_survives_restart(tmp_path):
    import time
    clock=['2026-09-01T20:02:00+00:00'];data=[feed_at(clock[0])]
    service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
    key=service.create(config())['id'];service.control(key,'activate')
    for day in (2,3):
        clock[0]=f'2026-09-{day:02}T20:02:00+00:00';data[0]=feed_at(clock[0],day)
        service=PaperService(tmp_path,lambda cfg:data[0],lambda:clock[0])
        service.start()
        try:
            deadline=time.monotonic()+5
            while service.get(key)['last_bar']!=bar(day).end and time.monotonic()<deadline:time.sleep(.02)
            assert service.get(key)['last_bar']==bar(day).end
        finally:service.stop()
    assert len(service.get(key)['accounts']['0']['fills'])==1


def test_equivalent_utc_instants_cannot_duplicate_bars_and_errors_redact_inputs(tmp_path):
    raw=feed_at('2026-09-01T20:02:00+00:00')
    duplicate={**raw['bars'][0],'start':'2026-09-01T09:30:00-04:00','end':'2026-09-01T16:00:00-04:00'}
    raw['bars'].append(duplicate)
    with pytest.raises(ValueError,match='Duplicate'):Feed.model_validate(raw)
    raw=feed_at('2026-09-01T20:02:00+00:00');raw['credential']='DO_NOT_EXPOSE_THIS'
    service=PaperService(tmp_path,lambda cfg:raw,lambda:'2026-09-01T20:02:00+00:00')
    key=service.create(config())['id'];ready=service.readiness(key)
    assert not ready['ready'] and 'DO_NOT_EXPOSE_THIS' not in str(ready)
