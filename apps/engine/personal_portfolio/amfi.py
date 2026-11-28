"""Official AMFI historical NAV adapter, verified against its public form and a public
two-day report on 2026-11-19. The form limits a selection to 90 calendar days.
Source: https://www.amfiindia.com/net-asset-value/nav-download
Text service: https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx

The report supplies valuation dates, scheme code, plan, option and both ISIN fields.
It does not timestamp first publication. This is a retrospective NAV series.
Only date ranges are transmitted to AMFI; identity selection happens locally.
"""
import csv
import hashlib
import io
import json
import re
import sqlite3
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from india.calendar import IST
from .imports import norm, number
from .store import location

URL = 'https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx'
HEADER = ['scheme code', 'nav name', 'plan', 'option', 'isin div payout isin growth',
          'isin div reinvestment', 'net asset value', 'date']
MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
MAX_PAGE = 24_000_000
MAX_TOTAL = 192_000_000


def _day(value):
    return f'{value.day:02d}-{MONTHS[value.month - 1]}-{value.year}'


def _report_date(value):
    try:
        d, m, y = value.split('-')
        return date(int(y), MONTHS.index(m.title()) + 1, int(d))
    except (ValueError, IndexError):
        raise ValueError('AMFI returned an invalid NAV date.') from None


def _fetch(transport, left, right):
    try:
        with transport(URL, params={'frmdt': _day(left), 'todt': _day(right)}, allow_redirects=False,
                       headers={'Accept': 'text/plain'}, timeout=(4, 25), stream=True) as response:
            if response.status_code != 200:
                raise ValueError('AMFI did not supply the selected report. Retry or import the downloaded file.')
            raw = bytearray()
            for chunk in response.iter_content(65536):
                raw.extend(chunk)
                if len(raw) > MAX_PAGE:
                    raise ValueError('AMFI report exceeds the download limit. Choose a shorter date range.')
            return bytes(raw)
    except requests.RequestException:
        raise ValueError('AMFI could not be reached. Retry or import the historical NAV file.') from None


def _select(raw, code, instrument, plan, option, left, right):
    try:
        source = raw.decode('utf-8-sig')
    except UnicodeError:
        raise ValueError('AMFI returned an unreadable historical text report.') from None
    reader = csv.reader(io.StringIO(source), delimiter=';')
    if [norm(field) for field in next(reader, [])] != HEADER:
        raise ValueError('AMFI historical NAV header changed. Review the downloaded report before importing.')
    for row_number, row in enumerate(reader, start=2):
        if not row or row[0].strip() != code:
            continue
        if len(row) != len(HEADER):
            raise ValueError('AMFI returned an incomplete NAV record for this scheme.')
        _, name, scheme_plan, scheme_option, payout, reinvest, nav, on = (field.strip() for field in row)
        if not name or not scheme_plan or not scheme_option:
            raise ValueError('The AMFI record does not identify its scheme, plan and option.')
        if plan and norm(plan) != norm(scheme_plan) or option and norm(option) != norm(scheme_option):
            raise ValueError('AMFI scheme plan or option differs from the requested holding.')
        aliases = {code, *(value for value in (payout, reinvest) if re.fullmatch(r'IN[A-Z0-9]{10}', value))}
        exact_name = norm(name)
        if re.search(r'\b(direct|regular)\b', exact_name) and re.search(r'\b(idcw|growth|dividend)\b', exact_name):
            aliases.add('scheme:' + exact_name)
        if instrument not in aliases:
            raise ValueError('Instrument must match this AMFI scheme code, an exact ISIN or its exact plan/option name.')
        day = _report_date(on)
        if not left <= day <= right:
            raise ValueError('AMFI returned a scheme observation outside the requested window.')
        price = number(nav)
        if price <= 0:
            raise ValueError('AMFI returned a non-positive NAV.')
        identity = (scheme_plan, scheme_option, payout, reinvest)
        yield day, name, identity, price, row_number


def historical_csv(code, start, end, instrument=None, *, plan=None, option=None, root=None, transport=None) -> bytes:
    """Stage matching public NAV records in canonical form; ledger confirmation is separate."""
    code = str(code).strip()
    if not re.fullmatch(r'[0-9]{6}', code):
        raise ValueError('Supply the exact six-digit AMFI scheme code.')
    try:
        left, end = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    except ValueError:
        raise ValueError('Use ISO dates for the AMFI historical window.') from None
    if not 0 <= (end - left).days < 90 or end > datetime.now(IST).date():
        raise ValueError('AMFI supports up to 90 calendar days per request through today.')
    instrument = str(instrument or code).strip()
    folder = Path(root or location())
    folder.mkdir(parents=True, exist_ok=True)
    archive = sqlite3.connect(folder / 'amfi-history.sqlite3', timeout=30)
    result = io.StringIO(newline='')
    writer = csv.writer(result)
    writer.writerow(['kind', 'date', 'instrument', 'name', 'wrapper', 'price', 'convention', 'status', 'reference'])
    try:
        with archive:
            archive.executescript("""
                CREATE TABLE IF NOT EXISTS reports (
                    sha TEXT PRIMARY KEY, content_zlib BLOB NOT NULL, first_retrieved_utc TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sources (
                    batch_sha TEXT NOT NULL, scheme_code TEXT NOT NULL, window_from TEXT NOT NULL,
                    window_to TEXT NOT NULL, sha TEXT NOT NULL, matched_rows TEXT NOT NULL,
                    PRIMARY KEY(batch_sha,window_from,sha));
            """)
            stamps, sources = {}, []
            total_bytes = 0
            scheme_identity = None
            while left <= end:
                right = min(end, left + timedelta(days=6))
                raw = _fetch(transport or requests.get, left, right)
                total_bytes += len(raw)
                if total_bytes > MAX_TOTAL:
                    raise ValueError('AMFI history exceeds the download limit. Split the date range.')
                matched = []
                for day, name, identity, price, row_num in _select(raw, code, instrument, plan, option, left, right):
                    if scheme_identity is not None and identity != scheme_identity:
                        raise ValueError('The scheme identifiers, plan or option changed in this interval. Review separate periods.')
                    scheme_identity = identity
                    if day in stamps and stamps[day] != (name, price):
                        raise ValueError('Conflicting AMFI NAVs for one scheme on the same date.')
                    stamps[day] = (name, price)
                    matched.append(row_num)
                digest = hashlib.sha256(raw).hexdigest()
                sources.append((code, left.isoformat(), right.isoformat(), digest, json.dumps(matched)))
                archive.execute('INSERT OR IGNORE INTO reports VALUES (?,?,?)', (
                    digest, zlib.compress(raw, level=3), datetime.now(timezone.utc).isoformat()))
                left = right + timedelta(days=1)
            if not stamps:
                raise ValueError('No NAV observed for that exact AMFI scheme and period. Check the code and dates.')
            for day, (name, price) in sorted(stamps.items()):
                writer.writerow(['mark', day, instrument, name, 'fund', format(price, 'f'), 'nav',
                                 f'AMFI {code} / {scheme_identity[0]} / {scheme_identity[1]}. Publication time unavailable.',
                                 f'AMFI:{code}:{instrument}:{day}'])
            content = result.getvalue().encode('utf-8')
            batch_sha = hashlib.sha256(content).hexdigest()
            archive.executemany('INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?,?)',
                                [(batch_sha, *source) for source in sources])
            return content
    finally:
        archive.close()
