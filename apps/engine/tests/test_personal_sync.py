"""No live provider, token or private statements are used in these regression tests."""
import csv
import hashlib
import io
import json
import sqlite3
from datetime import datetime, timedelta

import pytest
import requests

from india.calendar import IST
from personal_portfolio.sync import ArchiveError, GrowwArchive, GrowwClient


class Response:
    def __init__(self, payload=None, status=200, retry=None):
        self.status_code = status
        self.headers = {} if retry is None else {'Retry-After': retry}
        self.raw = json.dumps({'status': 'SUCCESS', 'payload': payload}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def iter_content(self, size):
        assert size <= 65536
        yield self.raw


class Fixture:
    def __init__(self, tmp_path, monkeypatch):
        monkeypatch.setenv('GROWW_ACCESS_TOKEN', 'mock-credential-only')
        self.now = datetime(2026, 11, 19, 17, 0, tzinfo=IST)
        self.calls = []
        self.delays = []
        self.fills = [dict(trade_date_time='2026-11-19T09:00:00Z', groww_order_id='orderA', groww_trade_id='groww1',
                           exchange_order_id='X001', exchange_trade_id='EX-1', quantity=3, price=125.25, product='CNC',
                           transaction_type='BUY', trade_status='COMPLETED', trading_symbol='TEST', isin='TEST-ISIN')]
        self.orders = [dict(groww_order_id='orderA', filled_quantity=3, order_status='COMPLETED', trading_symbol='TEST')]
        self.holdings = [{'isin': 'TEST-ISIN', 'quantity': 3, 'trading_symbol': 'TEST'}]
        self.fail = {}
        self.root = tmp_path
        self.archive = self.restart()

    def restart(self):
        return GrowwArchive(self.root, client=GrowwClient(transport=self.serve, sleep=self.delays.append), clock=lambda: self.now)

    def serve(self, url, **kwargs):
        assert url.startswith('https://api.groww.in/v1/')
        assert kwargs['allow_redirects'] is False
        assert kwargs['headers']['Authorization'] == 'Bearer mock-credential-only'
        assert 'mock-credential-only' not in str(kwargs['params'])
        route = url.split('/v1/')[1]
        params = kwargs['params']
        page = params.get('page', 0)
        self.calls.append((route, page))
        if failures := self.fail.get((route, page)):
            fail = failures.pop(0)
            if isinstance(fail, Exception):
                raise fail
            return fail
        rows = {'holdings/user': ('holdings', self.holdings), 'positions/user': ('positions', [{'trading_symbol': 'TEST'}]),
                'order/list': ('order_list', self.orders)}.get(route)
        if rows is None:
            rows = ('trade_list', [f for f in self.fills if f['groww_order_id'] == route.split('/')[-1]])
        key, records = rows
        size = params.get('page_size', 100)
        return Response({key: records[page*size:(page+1)*size]})


@pytest.fixture
def f(tmp_path, monkeypatch):
    return Fixture(tmp_path, monkeypatch)


def test_archived_pages_replay_identically_and_confirmed_fills_only(f):
    base = f.fills[0]
    f.fills = [dict(base, groww_trade_id=f'g{i}', exchange_trade_id=f't{i}') for i in range(51)]
    f.orders[0]['filled_quantity'] = 153
    f.orders.extend(dict(groww_order_id=f'o{i}', filled_quantity=0) for i in range(99))
    attempt = f.archive.sync()
    assert attempt['state'] == 'complete'
    assert ('order/list', 1) in f.calls and ('order/trades/orderA', 1) in f.calls
    data = f.archive.import_csv(attempt['id'])
    rows = list(csv.DictReader(io.StringIO(data.decode())))
    assert len([r for r in rows if r['kind'] == 'order']) == 100
    assert len({r['fill_id'] for r in rows if r['kind'] == 'buy'}) == 51
    assert [r['quantity'] for r in rows if r['kind'] == 'holding'] == ['3']
    assert sum(r['kind'] == 'reference' for r in rows) == 1  # position corroboration
    count = len(f.calls)
    restarted = f.restart()
    assert restarted.sync() == attempt and len(f.calls) == count
    assert restarted.import_csv(attempt['id']) == data
    with sqlite3.connect(restarted.path) as db:
        for digest, raw in db.execute('SELECT fingerprint,raw FROM pages'):
            assert hashlib.sha256(raw).hexdigest() == digest
            assert b'mock-credential-only' not in raw


def test_partial_pages_do_not_mark_complete_and_restart_recovers(f):
    f.fail['order/trades/orderA', 0] = [Response(status=401)]
    attempt = f.archive.sync()
    assert attempt['state'] == 'partial' and attempt['pages'] == 3
    assert 'authorization' in attempt['detail']
    with pytest.raises(ArchiveError, match='completed'):
        f.archive.import_csv(attempt['id'])
    recovered = f.restart().sync()
    assert recovered['id'] != attempt['id'] and recovered['state'] == 'complete'


@pytest.mark.parametrize('failure', [Response(status=403), Response(status=302), Response({'echo': 'mock-credential-only'}),
                                     requests.ConnectionError('Bearer mock-credential-only'), Response(status=429, retry='60')])
def test_credentials_and_upstream_failures_never_enter_results_or_archive(f, failure):
    f.fail['holdings/user', 0] = [failure] * 3
    result = f.archive.sync()
    assert result['state'] == 'partial'
    assert 'mock-credential-only' not in json.dumps(f.archive.status())
    assert b'mock-credential-only' not in f.archive.path.read_bytes()


def test_rate_limit_retry_and_malformed_or_changed_pages(f):
    f.fail['holdings/user', 0] = [Response(status=429, retry='2')]
    f.orders[0]['filled_quantity'] += 1
    assert 'quantity disagrees' in f.archive.sync()['detail']
    assert 2 in f.delays
    f.fills[0]['quantity'] = 4
    f.fail['order/list', 0] = [Response({})]
    assert 'Invalid Groww order_list' in f.archive.sync()['detail']
    f.orders.append(f.orders[0])
    assert 'repeated' in f.archive.sync()['detail']


def test_intraday_cutoff_rechecked_special_sessions_and_missed_restart(f):
    f.archive.configure(True)
    f.now = f.now.replace(hour=15, minute=30)
    result = f.archive.sync()
    assert result['state'] == 'intraday'
    with pytest.raises(ArchiveError):
        f.archive.import_csv(result['id'])
    f.archive.tick()
    assert len(f.archive.status()['attempts']) == 1
    f.now = f.now.replace(hour=16, minute=15)
    f.archive.tick()
    assert f.archive.status()['attempts'][0]['state'] == 'complete'
    f.now += timedelta(days=6)  # Nov 20 and 23 open; weekend and Nov 24 NSE holiday.
    f.fills.clear()
    f.orders.clear()
    restarted = f.restart()
    restarted.tick()
    assert restarted.status()['missed_sessions'] == ['2026-11-20', '2026-11-23']
    assert restarted.status()['attempts'][0]['session'] == '2026-11-25'
    restarted.configure(False)
    f.now += timedelta(days=1)
    calls = len(f.calls)
    restarted.tick()
    assert len(f.calls) == calls
    f.now = f.now.replace(month=11, day=8)
    assert restarted.sync()['state'] == 'complete'  # Weekend Muhurat session
    f.now = f.now.replace(year=2027)
    with pytest.raises(ValueError, match='calendar'):
        restarted.sync()


def test_allowlist_and_missing_auth(f, monkeypatch):
    for path in ('order/create', 'order/list?x', 'order/trades/../create', 'order/trades/a/b', 'https://elsewhere/'):
        with pytest.raises(ArchiveError, match='Unsupported'):
            f.archive.client.fetch(path, {})
    assert not f.calls
    monkeypatch.delenv('GROWW_ACCESS_TOKEN')
    f.archive.configure(True)
    f.archive.tick()
    assert not f.archive.status()['configured'] and not f.calls
    assert 'local backend' in f.archive.sync()['detail']


def test_non_delivery_fills_and_positions_are_only_evidence(f):
    f.fills[0]['product'] = 'MIS'
    attempt = f.archive.sync()
    rows = list(csv.DictReader(io.StringIO(f.archive.import_csv(attempt['id']).decode())))
    assert [r['kind'] for r in rows] == ['holding', 'reference', 'order', 'reference']
