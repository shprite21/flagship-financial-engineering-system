"""Current-day Groww cash-segment archive. Source pages never leave the private store.

Protocol references (verified 2026-11-19):
https://groww.in/trade-api/docs/curl/{orders,portfolio,backtesting,live-data}
https://nsearchives.nseindia.com/content/circulars/CMTR72349.pdf
https://nsearchives.nseindia.com/content/circulars/CMTR76941.pdf
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

from india.calendar import IST, session
from india.data import GrowwReadOnly


class ArchiveError(ValueError):
    """Public, credential-free explanation of an unavailable provider archive."""


def _eligible(day):
    # NSE 2026 cash calendar plus the budget and Muhurat weekend sessions.
    return session(day) or day.isoformat() in {'2026-02-01', '2026-11-08'}


def _retry_delay(header, attempt):
    try:
        return max(0, float(header))
    except (TypeError, ValueError):
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 2 ** attempt


class GrowwClient(GrowwReadOnly):
    """Reuse quote and historical-candle transformations with a fixed-host transport."""

    def __init__(self, *, transport=None, sleep=time.sleep):
        self.transport = transport or requests.get
        self.sleep = sleep

    def fetch(self, endpoint, params):
        allowed = {'holdings/user', 'positions/user', 'order/list', 'historical/candles', 'live-data/quote'}
        if endpoint not in allowed and not re.fullmatch(r'order/trades/[A-Za-z0-9_-]{1,100}', endpoint):
            raise ArchiveError('Unsupported Groww read operation.')
        token = os.getenv('GROWW_ACCESS_TOKEN', '')
        if not token:
            raise ArchiveError('Set GROWW_ACCESS_TOKEN on the local backend and restart to use sync.')
        headers = {'Authorization': 'Bearer ' + token, 'X-API-VERSION': '1.0', 'Accept': 'application/json'}
        for attempt in range(3):
            try:
                # This also keeps sequential requests below the shared non-trading API quota.
                self.sleep(0.13)
                with self.transport('https://api.groww.in/v1/' + endpoint, params=params, headers=headers,
                                    allow_redirects=False, timeout=(3, 12), stream=True) as response:
                    code = response.status_code
                    if code in (401, 403):
                        raise ArchiveError('Groww authorization failed. Renew the local token and check subscription access.')
                    if code == 429 or 500 <= code < 600:
                        delay = _retry_delay(response.headers.get('Retry-After'), attempt)
                        if attempt == 2 or delay > 15:
                            reason = 'rate limit' if code == 429 else 'service interruption'
                            raise ArchiveError(f'Groww {reason}. Retry after the provider window.')
                    elif code == 200:
                        raw = bytearray()
                        for chunk in response.iter_content(65536):
                            raw.extend(chunk)
                            if len(raw) > 4_000_000:
                                raise ArchiveError('Groww response exceeded the 4 MB page limit.')
                        if token.encode() in raw:
                            raise ArchiveError('Groww returned credential material. Response discarded.')
                        try:
                            parsed = json.loads(raw, parse_float=str)
                        except (ValueError, UnicodeError, RecursionError):
                            raise ArchiveError('Groww returned invalid JSON.') from None
                        if not isinstance(parsed, dict) or parsed.get('status') != 'SUCCESS' or not isinstance(parsed.get('payload'), dict):
                            raise ArchiveError('Groww declined the read or returned an invalid response. Check authorization.')
                        return parsed['payload'], bytes(raw)
                    else:
                        raise ArchiveError('Groww declined the read. Check authorization and API access.')
            except requests.RequestException:
                if attempt == 2:
                    raise ArchiveError('Groww connection failed. Retry this session.') from None
                delay = 2 ** attempt
            self.sleep(delay)

    def get(self, endpoint, params):
        return self.fetch(endpoint, params)[0]


def _rows(payload, key):
    rows = payload.get(key)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ArchiveError(f'Invalid Groww {key} page. Retry before importing.')
    return rows


def _quantity(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ArchiveError('Groww returned an invalid quantity.') from None
    if not result.is_finite() or result < 0:
        raise ArchiveError('Groww returned an invalid quantity.')
    return result


def _trade_day(value):
    try:
        stamp = datetime.fromisoformat(value)
        return (stamp.astimezone(IST) if stamp.tzinfo else stamp).date().isoformat()
    except (ValueError, TypeError):
        raise ArchiveError('A Groww fill is missing a valid trade date.') from None


class GrowwArchive:
    """Only a completed post-close retrieval is eligible for ledger import preview."""

    def __init__(self, root: Path, *, client=None, clock=None):
        self.path = Path(root) / 'groww-archive.sqlite3'
        self.client = client or GrowwClient()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.sync_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.worker = None
        self.worker_error = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, enabled INTEGER, cursor TEXT);
                INSERT OR IGNORE INTO settings VALUES (1,0,NULL);
                CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY, session TEXT, started TEXT,
                    state TEXT, detail TEXT, pages INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS pages (attempt INTEGER, resource TEXT, page INTEGER, captured TEXT,
                    fingerprint TEXT, raw BLOB, PRIMARY KEY(attempt,resource,page));
                CREATE TABLE IF NOT EXISTS gaps (session TEXT PRIMARY KEY);
            """)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def status(self):
        with self._db() as db:
            enabled = bool(db.execute('SELECT enabled FROM settings').fetchone()[0])
            attempts = [dict(row) for row in db.execute('SELECT * FROM attempts ORDER BY id DESC LIMIT 60')]
            missed = [row[0] for row in db.execute('SELECT session FROM gaps ORDER BY session')]
        return {'enabled': enabled, 'configured': bool(os.getenv('GROWW_ACCESS_TOKEN')), 'attempts': attempts,
                'missed_sessions': missed, 'worker_error': self.worker_error,
                'coverage': 'Groww cash-segment orders and fills, current positions and demat holdings. '
                            'Import reports for external cash, charges, funds and missed sessions.'}

    def configure(self, enabled: bool):
        if type(enabled) is not bool:
            raise ValueError('Archive selection must be true or false.')
        with self._db() as db:
            db.execute('UPDATE settings SET enabled=?,cursor=? WHERE enabled<>?',
                       (enabled, self.clock().astimezone(IST).date().isoformat(), enabled))
        return self.status()

    def _collect(self, attempt, day):
        page_count = byte_count = 0

        def read(resource, page, params, key):
            nonlocal page_count, byte_count
            if self.stop_event.is_set():
                raise ArchiveError('Archive interrupted. Retry the session.')
            payload, raw = self.client.fetch(resource, params)
            page_count += 1
            byte_count += len(raw)
            if page_count > 1200 or byte_count > 32_000_000:
                raise ArchiveError('Daily archive exceeded its retrieval limit. Import the downloaded report.')
            with self._db() as db:
                db.execute('INSERT INTO pages VALUES (?,?,?,?,?,?)', (attempt, resource, page,
                           self.clock().astimezone(timezone.utc).isoformat(), hashlib.sha256(raw).hexdigest(), raw))
                db.execute('UPDATE attempts SET pages=? WHERE id=?', (page_count, attempt))
            return _rows(payload, key)

        def paged(resource, key, identity, size):
            records = []
            seen = set()
            for page in range(100):
                rows = read(resource, page, {'segment': 'CASH', 'page': page, 'page_size': size}, key)
                if len(rows) > size:
                    raise ArchiveError('Oversized Groww page. Retry the session.')
                for row in rows:
                    ref = row.get(identity)
                    if not isinstance(ref, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', ref) or ref in seen:
                        raise ArchiveError('Missing or repeated Groww reference across pages. Retry the session.')
                    seen.add(ref)
                    records.append(row)
                if len(rows) < size:
                    return records
            raise ArchiveError('Groww pagination exceeded the page limit. Import the downloaded report.')

        read('holdings/user', 0, {}, 'holdings')
        read('positions/user', 0, {'segment': 'CASH'}, 'positions')
        orders = paged('order/list', 'order_list', 'groww_order_id', 100)
        for order in orders:
            order_id = order['groww_order_id']
            fills = paged('order/trades/' + order_id, 'trade_list', 'groww_trade_id', 50)
            total = Decimal(0)
            for fill in fills:
                if fill.get('groww_order_id') != order_id or _trade_day(fill.get('trade_date_time')) != day:
                    raise ArchiveError('Order and fill date or reference disagree. Retry or reconcile with the contract note.')
                if fill.get('trade_status') in ('COMPLETED', 'EXECUTED'):
                    total += _quantity(fill.get('quantity'))
            if total != _quantity(order.get('filled_quantity')):
                raise ArchiveError('Order filled quantity disagrees with retrieved trades. Retry later or import the contract note.')

    def sync(self):
        if not self.sync_lock.acquire(blocking=False):
            raise ArchiveError('A Groww archive retrieval is already running.')
        try:
            now = self.clock().astimezone(IST)
            day = now.date().isoformat()
            if not _eligible(now.date()):
                raise ArchiveError('No scheduled NSE cash session today. Use statements for earlier sessions.')
            with self._db() as db:
                complete = db.execute("SELECT * FROM attempts WHERE session=? AND state='complete' LIMIT 1", (day,)).fetchone()
                if complete:
                    return dict(complete)
                opened = now.astimezone(timezone.utc).isoformat()
                attempt = db.execute("INSERT INTO attempts(session,started,state,detail) VALUES (?,?,'partial',?)",
                                     (day, opened, 'Retrieval interrupted or still in progress. Retry this session.')).lastrowid
            try:
                self._collect(attempt, day)
                if now.date() != self.clock().astimezone(IST).date():
                    raise ArchiveError('The trading date changed during retrieval. Import the downloaded reports.')
                if (now.hour, now.minute) >= (16, 15):
                    state, detail = 'complete', 'Post-close pages archived. Preview the batch to review ledger entries.'
                else:
                    state, detail = 'intraday', 'Intraday observation. Retrieve again after the 16:15 IST trade-modification cutoff.'
            except ArchiveError as exc:
                state, detail = 'partial', str(exc)
            with self._db() as db:
                db.execute('UPDATE attempts SET state=?,detail=? WHERE id=?', (state, detail, attempt))
                return dict(db.execute('SELECT * FROM attempts WHERE id=?', (attempt,)).fetchone())
        finally:
            self.sync_lock.release()

    def tick(self):
        now = self.clock().astimezone(IST)
        with self._db() as db:
            setting = db.execute('SELECT enabled,cursor FROM settings').fetchone()
            if not setting['enabled']:
                return
            day = date.fromisoformat(setting['cursor'])
            while day < now.date():
                complete = db.execute("SELECT 1 FROM attempts WHERE session=? AND state='complete'", (day.isoformat(),)).fetchone()
                if _eligible(day) and not complete:
                    db.execute('INSERT OR IGNORE INTO gaps VALUES (?)', (day.isoformat(),))
                day += timedelta(days=1)
            db.execute('UPDATE settings SET cursor=?', (day.isoformat(),))
            if not _eligible(now.date()) or (now.hour, now.minute) < (16, 15):
                return
            recent = db.execute('SELECT started,state FROM attempts WHERE session=? ORDER BY id DESC LIMIT 1',
                                (day.isoformat(),)).fetchone()
        if recent and (recent['state'] == 'complete' or now - datetime.fromisoformat(recent['started']) < timedelta(minutes=15)):
            return
        if os.getenv('GROWW_ACCESS_TOKEN'):
            self.sync()

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        self.stop_event.clear()

        def run():
            while not self.stop_event.is_set():
                try:
                    self.tick()
                    self.worker_error = None
                except (ValueError, sqlite3.Error, OSError):
                    self.worker_error = 'Archive paused. Check the verified NSE calendar, private storage and recent retrievals.'
                self.stop_event.wait(60)

        self.worker = threading.Thread(target=run, name='groww-read-archive', daemon=True)
        self.worker.start()

    def stop(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=2)

    def import_csv(self, attempt: int) -> bytes:
        """Deterministic preview of independently confirmed fills and same-date statements.

        Settlement dates and charges are absent from the API. Supplement from contract
        notes. Positions and non-delivery trades are reference-only within this boundary.
        """
        output = io.StringIO(newline='')
        fields = ('kind', 'date', 'account', 'instrument', 'name', 'wrapper', 'order_id', 'fill_id',
                  'quantity', 'price', 'settlement', 'reference', 'status', 'coverage','symbol','exchange')
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        with self._db() as db:
            record = db.execute('SELECT session,state FROM attempts WHERE id=?', (attempt,)).fetchone()
            if not record or record['state'] != 'complete':
                raise ArchiveError('Select a completed post-close archive before import.')
            day = record['session']
            candidates={}
            for archived in db.execute("SELECT raw FROM pages WHERE attempt=? AND resource IN ('holdings/user','order/list')",(attempt,)):
                source=json.loads(archived['raw'])['payload']
                for obj in source.get('holdings',source.get('order_list',[])):
                    if obj.get('trading_symbol') and obj.get('isin'):
                        candidates.setdefault(obj['trading_symbol'],set()).add(obj['isin'])
            for page in db.execute('SELECT resource,raw FROM pages WHERE attempt=? ORDER BY rowid', (attempt,)):
                endpoint = page['resource']
                payload = json.loads(page['raw'], parse_float=str)['payload']
                key = {'holdings/user': 'holdings', 'positions/user': 'positions', 'order/list': 'order_list'}.get(endpoint, 'trade_list')
                for row in payload[key]:
                    ids=candidates.get(row.get('trading_symbol'),set())
                    isin = row.get('isin') or (next(iter(ids)) if len(ids)==1 else '')
                    data = {'date': day, 'account': 'Groww', 'instrument': isin, 'name': row.get('trading_symbol'),
                            'symbol':row.get('trading_symbol'),'exchange':row.get('exchange'),
                            'order_id': row.get('groww_order_id'), 'quantity': row.get('quantity'), 'kind': 'reference'}
                    if key == 'holdings':
                        data.update(kind='holding', coverage='equity')
                    elif key == 'order_list':
                        data.update(kind='order', reference=row.get('exchange_order_id') or row.get('order_reference_id'),
                                    status=row.get('order_status'), price=row.get('average_fill_price'))
                    elif key == 'trade_list':
                        side = str(row.get('transaction_type', '')).lower()
                        if row.get('product') == 'CNC' and side in ('buy', 'sell') and row.get('trade_status') in ('COMPLETED', 'EXECUTED'):
                            data['kind'] = side
                        data.update(fill_id=row.get('exchange_trade_id') or row['groww_trade_id'],
                                    date=_trade_day(row.get('trade_date_time')), reference=row.get('exchange_order_id'),
                                    status=row.get('trade_status'), price=row.get('price'))
                    writer.writerow(data)
        return output.getvalue().encode('utf-8')
