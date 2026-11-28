import csv
import hashlib
import io
import sqlite3
import zlib

import pytest

from personal_portfolio import amfi


HEADER = 'Scheme Code;NAV Name;Plan;Option;ISIN Div Payout/ISIN Growth;ISIN Div Reinvestment;Net Asset Value;Date'
DIRECT = '900001;Synthetic Fund - Direct Growth;Direct Plan;Growth Option;INF000TEST01;;12.3456;01-Apr-2024'
REGULAR = '900002;Synthetic Fund - Growth;Regular Plan;Growth Option;INF000TEST02;;9.8765;01-Apr-2024'
IDCW = '900003;Synthetic Fund - Direct IDCW;Direct Plan;IDCW Option;INF000TEST03;INF000TEST04;8.0000;01-Apr-2024'


class TextResponse:
    status_code = 200

    def __init__(self, *rows):
        self.raw = ('\r\n'.join((HEADER, '', 'Synthetic AMC', *rows)) + '\r\n').encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def iter_content(self, size):
        yield self.raw


def staged(root, responses, *, start='2024-04-01', end='2024-04-01', code='900001', **options):
    calls = []

    def read(url, **args):
        assert url == 'https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx'
        assert args['allow_redirects'] is False and args['stream'] is True
        assert set(args['params']) == {'frmdt', 'todt'}
        assert 'Authorization' not in args['headers']
        calls.append(args['params'])
        return responses[len(calls) - 1]

    result = amfi.historical_csv(code, start, end, root=root, transport=read, **options)
    return result, calls


def test_exact_option_staged_with_archived_original_and_hash(tmp_path):
    first = TextResponse(DIRECT, REGULAR, IDCW)
    last = TextResponse(DIRECT.replace('01-Apr', '08-Apr').replace('12.3456', '12.3500'))
    result, calls = staged(tmp_path, [first, last], end='2024-04-08', instrument='INF000TEST01',
                           plan='Direct Plan', option='Growth Option')
    assert calls == [{'frmdt': '01-Apr-2024', 'todt': '07-Apr-2024'}, {'frmdt': '08-Apr-2024', 'todt': '08-Apr-2024'}]
    rows = list(csv.DictReader(io.StringIO(result.decode())))
    assert [r['price'] for r in rows] == ['12.3456', '12.3500']
    assert all(r['instrument'] == 'INF000TEST01' and r['convention'] == 'nav' for r in rows)
    assert all('Publication time unavailable' in r['status'] and 'published' not in r for r in rows)
    with sqlite3.connect(tmp_path / 'amfi-history.sqlite3') as db:
        stored = db.execute('SELECT s.sha,r.content_zlib,s.matched_rows FROM sources s JOIN reports r ON r.sha=s.sha '
                            'WHERE batch_sha=? ORDER BY window_from', (hashlib.sha256(result).hexdigest(),)).fetchall()
    assert [zlib.decompress(row[1]) for row in stored] == [first.raw, last.raw]
    assert [hashlib.sha256(zlib.decompress(row[1])).hexdigest() for row in stored] == [row[0] for row in stored]
    assert all(row[2] == '[4]' for row in stored)
    actual, _ = staged(tmp_path, [first], instrument='scheme:synthetic fund direct growth')
    assert b'scheme:synthetic fund direct growth' in actual
    reinvest, _ = staged(tmp_path, [first], code='900003', instrument='INF000TEST04')
    assert b'IDCW Option' in reinvest


@pytest.mark.parametrize('options,reason', [
    ({'instrument': 'INF000TEST02'}, 'Instrument'),
    ({'instrument': 'scheme:synthetic fund growth'}, 'Instrument'),
    ({'plan': 'Regular Plan'}, 'plan or option'),
    ({'option': 'IDCW Option'}, 'plan or option'),
    ({'code': '900005'}, 'No NAV observed'),
    ({'start': '2024-01-01', 'end': '2024-03-31'}, '90 calendar days'),
    ({'code': 'abc'}, 'six-digit'),
])
def test_ineligible_requests_do_not_stage_a_series(tmp_path, options, reason):
    with pytest.raises(ValueError, match=reason):
        staged(tmp_path, [TextResponse(DIRECT, REGULAR, IDCW)], **options)


def test_bad_series_and_partial_retrieval_rollback(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match='Conflicting AMFI'):
        staged(tmp_path, [TextResponse(DIRECT, DIRECT.replace('12.3456', '1'))])
    with pytest.raises(ValueError, match='changed'):
        staged(tmp_path, [TextResponse(DIRECT, DIRECT.replace('Direct Plan', 'Regular Plan'))])
    with pytest.raises(ValueError, match='outside'):
        staged(tmp_path, [TextResponse(DIRECT.replace('01-Apr', '02-Apr'))])
    invalid = TextResponse()
    invalid.raw = b'<html>Unavailable</html>'
    with pytest.raises(ValueError, match='header changed'):
        staged(tmp_path, [TextResponse(DIRECT), invalid], end='2024-04-08')
    with sqlite3.connect(tmp_path / 'amfi-history.sqlite3') as db:
        assert db.execute('SELECT count(*) FROM reports').fetchone()[0] == 0
    monkeypatch.setattr(amfi, 'MAX_PAGE', 20)
    with pytest.raises(ValueError, match='download limit'):
        staged(tmp_path, [TextResponse(DIRECT)])
