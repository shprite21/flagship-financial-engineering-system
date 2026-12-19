"""Only fictional report marks and clocks. No source credentials or exchange rows."""
from datetime import date, datetime, timedelta, timezone
from math import exp, log, sqrt
from statistics import NormalDist
from types import SimpleNamespace
import json
import subprocess
import sys

import pytest

from evidence.storage import canonical, digest
from monument.eod_mark_quality import ExpiryTerms, MarkQualityRequest, artifact, assess

SESSION = date(2026, 7, 29)
MATURITY = date(2027, 1, 28)
VALUATION = datetime(2026, 7, 29, 10, tzinfo=timezone.utc)
RECEIVED = VALUATION + timedelta(hours=2)
END = datetime(2027, 1, 28, 10, tzinfo=timezone.utc)
ASSUMPTIONS = ExpiryTerms(expiry=MATURITY, valuation_at=VALUATION, expires_at=END,
                         known_at=VALUATION-timedelta(seconds=1), rate=.04, dividend=.01,
                         assumption='a'*64)


def price(strike, side):
    # Independent closed form using the standard-library CDF and a prepaid-forward formula.
    t = (END - VALUATION).total_seconds() / (365*86400)
    vol = .25
    f = 100 * exp((.04 - .01) * t)
    sign = 1 if side == 'CE' else -1
    dplus = (log(f / strike) + .5 * vol**2 * t) / (vol * sqrt(t))
    dminus = dplus - vol * sqrt(t)
    return round(100 * exp(-.04*t) * sign * (
        f * NormalDist().cdf(sign*dplus) - strike * NormalDist().cdf(sign*dminus)
    ))


def row(strike, side, **changes):
    model = dict(expiry=MATURITY, strike_paise=strike*100, side=side, kind='IDO',
                 underlying_paise=10000, contract_id=f'FICT:{strike}:{side}',
                 instrument_version=digest([strike,side]), close_paise=price(strike,side),
                 settlement_paise=price(strike,side), volume=3)
    return SimpleNamespace(**(model | changes))


def normalized(rows=None, **changes):
    model = dict(session=SESSION, received=RECEIVED, archive='9'*64, classification='synthetic-fixture',
                 rows=tuple(row(k,s) for k in (90,100,120) for s in ('CE','PE')) if rows is None else tuple(rows))
    return SimpleNamespace(**(model | changes))


def request(**changes):
    return MarkQualityRequest(**({
        'session':SESSION, 'source_archive':'9'*64, 'basis':'close', 'cutoff':RECEIVED,
        'per_mark_tolerance_paise':1, 'terms':(ASSUMPTIONS,),
    } | changes))


def marked(table):
    return table['report']['expiries'][0]


def test_hand_parity_and_independent_vol_and_greeks_on_irregular_strikes():
    result = assess(normalized(), request())
    totals = result['report']['totals']
    assert totals == dict(option_rows=6,marked_rows=6,iv_rows=6,bound_flags=0,ladder_flags=0,
                          strike_groups=3,compared_pairs=3,parity_flags=0)
    table = marked(result)
    t = table['years_act365f']
    assert t == (END-VALUATION).days/365
    for pair in table['strikes']:
        k = pair['strike_paise']/100
        assert pair['observed_call_minus_put'] == (price(k,'CE')-price(k,'PE'))/100
        assert pair['model_call_minus_put'] == pytest.approx(100*exp(-.01*t)-k*exp(-.04*t))
        assert abs(pair['residual_points']) <= .02
        assert pair['discrepancy'] is False
    center = [m['model'] for m in table['option_marks'] if m['strike_paise'] == 10000]
    assert all(m['iv'] == pytest.approx(.25, abs=.0003) for m in center)
    assert center[0]['greeks']['delta_per_index_point'] - center[1]['greeks']['delta_per_index_point'] == pytest.approx(
        exp(-.01*t), abs=.0002)
    assert result['execution'] == 'disabled' and not result['eligible_for_fill_labels']


def test_close_vs_settlement_missing_volume_and_counterpart_do_not_mix():
    shape = normalized(rows=[
        row(90, 'CE', volume=0, close_paise=900),
        row(90, 'PE', settlement_paise=None),
        row(100, 'CE'), row(100, 'PE', close_paise=None), row(120, 'CE')
    ])
    closes = marked(assess(shape,request()))
    assert [x['status'] for x in closes['strikes']] == [
        'counterpart_has_no_mark','counterpart_has_no_mark','counterpart_missing']
    assert closes['option_marks'][0]['mark_exclusion'] == 'zero_report_volume'
    assert closes['option_marks'][3]['mark_exclusion'] == 'close_missing_or_nonpositive'
    settlement = marked(assess(shape,request(basis='settlement')))
    assert [x['status'] for x in settlement['strikes']] == [
        'counterpart_has_no_mark','conditional_comparison','counterpart_missing']
    assert settlement['option_marks'][0]['used_mark_paise'] == price(90,'CE')
    assert settlement['option_marks'][1]['mark_exclusion'] == 'settlement_missing_or_nonpositive'


def test_local_clock_boundary_and_future_assumptions_do_not_leak():
    source = normalized()
    early = request(cutoff=RECEIVED-timedelta(microseconds=1))
    a = assess(source, early)
    b = assess(normalized(rows=[],received=RECEIVED+timedelta(days=1)), early)
    assert artifact(a) == artifact(b)
    assert 'received' not in a and a['status'] == 'archive_not_known' and a['report'] is None

    missing = assess(source, request(terms=()))
    future = ASSUMPTIONS.model_copy(update={'known_at':RECEIVED+timedelta(microseconds=1)})
    assert missing == assess(source, request(terms=(future,)))
    assert marked(missing)['terms_exclusion'] == 'expiry_terms_unavailable'
    too_late = ASSUMPTIONS.model_copy(update={'known_at':VALUATION+timedelta(microseconds=1)})
    assert marked(assess(source,request(terms=(too_late,))))['terms_exclusion'] == 'terms_known_after_valuation'
    exact = ASSUMPTIONS.model_copy(update={'known_at':VALUATION})
    assert marked(assess(source,request(terms=(exact,))))['terms_exclusion'] is None


def test_no_silent_repair_of_bounds_parity_or_irregular_convexity():
    data = normalized(rows=[
        row(90,'CE',close_paise=1), row(90,'PE'),
        row(100,'CE',close_paise=1100), row(100,'PE'),
        row(120,'CE',close_paise=50), row(120,'PE')
    ])
    result = assess(data,request())
    table = marked(result)
    assert result['report']['totals']['parity_flags'] >= 2
    assert table['option_marks'][0]['model']['iv_status'] == 'bounds'
    assert table['option_marks'][0]['model']['iv'] is None
    assert table['option_marks'][0]['model']['bound_discrepancy']
    assert table['option_marks'][0]['used_mark_paise'] == 1
    ce = [item for item in table['ladder_discrepancies'] if item['side']=='CE']
    assert [item['constraint'] for item in ce] == ['vertical','convexity']
    assert ce[1]['strikes_paise'] == [9000,10000,12000]


def test_scope_expiry_source_and_private_rights_guards():
    assert marked(assess(normalized(rows=[row(100,'CE',expiry=SESSION)]),request()))[
        'terms_exclusion'] == 'same_session_or_expired'
    assert marked(assess(normalized(rows=[row(100,'CE'),row(100,'PE',underlying_paise=10001)]),request()))[
        'terms_exclusion'] == 'inconsistent_reported_underlying'
    with pytest.raises(ValueError):
        assess(normalized(), request(source_archive='8'*64))
    with pytest.raises(ValueError):
        assess(normalized(rows=[row(100,'CE'),row(100,'CE')]),request())
    with pytest.raises(ValueError):
        assess(normalized(classification='private-retrospective',allowed_purposes=('retrospective-backtest',)),request())
    assert assess(normalized(classification='private-retrospective',allowed_purposes=('retrospective-research',)),request())[
        'classification'] == 'private-retrospective'
    with pytest.raises(ValueError):
        request(terms=(ASSUMPTIONS,ASSUMPTIONS))


def test_cli_with_actual_normalized_archive_and_exact_replay(tmp_path):
    from data.nse_fo_daily import fixture_files, inspect_archive, export_archive

    raw, receipt = fixture_files()
    original = tmp_path/'fixture.zip'
    original.write_bytes(raw)
    observed = inspect_archive(original, receipt)
    export = tmp_path/'export.json'
    export.write_bytes(export_archive(observed))
    plan = tmp_path/'plan.json'
    venue_time = datetime.combine(observed.session, VALUATION.time(), tzinfo=timezone.utc)
    eligible_expiries = sorted({r.expiry for r in observed.rows if r.kind == 'IDO' and r.expiry > observed.session})
    assert eligible_expiries
    plan.write_text(MarkQualityRequest(
        session=observed.session, cutoff=observed.received, source_archive=observed.archive,
        basis='settlement', per_mark_tolerance_paise=1, terms=tuple(
            ExpiryTerms(expiry=d, valuation_at=venue_time,
                        expires_at=datetime.combine(d,venue_time.time(),tzinfo=timezone.utc),
                        known_at=venue_time-timedelta(seconds=1), rate=.04,dividend=.01,assumption='a'*64)
            for d in eligible_expiries)).model_dump_json(),encoding='utf-8')
    cmd = [sys.executable,'-B','-m','monument.eod_mark_quality',str(export),str(plan)]
    first = subprocess.check_output(cmd)
    assert first == subprocess.check_output(cmd)
    windows_text_stream = [
        sys.executable, '-B', '-c',
        "import sys; sys.stdout.reconfigure(newline='\\r\\n'); "
        "from monument.eod_mark_quality import main; raise SystemExit(main())",
        str(export), str(plan),
    ]
    assert first == subprocess.check_output(windows_text_stream)
    out = json.loads(first)
    assert out['id'] == digest(out['result'])
    assert out['result']['normalized_export_sha256'] == digest(export.read_bytes())
    assert 'nse_fo_daily.py' in out['result']['source_sha256']
    assert out['result']['report']['totals']['option_rows'] > 0
    assert canonical(out)+'\n' == first.decode()

    export.write_bytes(export.read_bytes()+b' ')
    rejected = subprocess.run(cmd, capture_output=True)
    assert rejected.returncode == 2 and not rejected.stdout


def test_private_cli_reverifies_original_and_never_prints_marks(private_nse_tmp_path):
    from data.nse_fo_daily import RightsRecord, fixture_files, inspect_archive, export_archive

    # Invent both the source and paperwork only for the machine gate test.
    now = datetime.now(timezone.utc) - timedelta(seconds=2)
    day = (now - timedelta(days=1)).date()
    mock_bytes, fixture = fixture_files(day)
    grant = RightsRecord(
        version=1, product='NSE-FO-UDIFF-FINAL', source='nse-written-agreement',
        agreement_sha256='a'*64, reviewed_utc=now-timedelta(days=2),
        use_from_utc=now-timedelta(days=3), use_until_utc=now+timedelta(days=1),
        retain_until_utc=now+timedelta(days=2), first_session=day, last_session=day,
        purposes=('retrospective-research',), private_local_retention=True,
        private_local_normalization=True, share_or_redistribute=False)
    receipt = fixture.model_copy(update={'classification':'private-retrospective','rights':grant.id()})
    source_path, receipt_path, rights_path = (private_nse_tmp_path/n for n in ('file.zip','receipt.json','rights.json'))
    source_path.write_bytes(mock_bytes)
    receipt_path.write_text(receipt.model_dump_json(), encoding='utf-8')
    rights_path.write_text(grant.model_dump_json(), encoding='utf-8')
    normalized_path, plan, dest = (private_nse_tmp_path/n for n in ('normalized.json','plan.json','private-result.json'))
    normalized_path.write_bytes(export_archive(inspect_archive(
        source_path,receipt,rights_path,approved_rights_id=grant.id(),as_of=now)))
    plan.write_text(MarkQualityRequest(
        session=day, cutoff=receipt.received, source_archive=receipt.archive,
        basis='close', per_mark_tolerance_paise=1, terms=()).model_dump_json(),encoding='utf-8')
    cmd = [sys.executable, '-B', '-m', 'monument.eod_mark_quality', str(normalized_path), str(plan)]
    assert subprocess.run(cmd,capture_output=True).returncode == 2
    assert not dest.exists()
    cmd += ['--source-file',str(source_path),'--receipt',str(receipt_path),'--rights',str(rights_path),
            '--approved-rights-id',grant.id(),'--verification-as-of',now.isoformat(),'--private-result',str(dest)]
    proc = subprocess.run(cmd,check=True,capture_output=True)
    brief = json.loads(proc.stdout)
    assert proc.stdout == (canonical(brief) + '\n').encode('utf-8')
    assert set(brief) == {'id','status','execution','private_result_written'}
    record = json.loads(dest.read_bytes())
    assert record['id'] == brief['id'] and record['result']['report']['totals']['option_rows'] > 0
    before = dest.read_bytes()
    assert subprocess.run(cmd,capture_output=True).returncode == 2
    assert dest.read_bytes() == before
    source_path.write_bytes(mock_bytes[:-1]+bytes([mock_bytes[-1]^1]))
    other = dest.with_name('other-result.json')
    rejected = subprocess.run(cmd[:-1]+[str(other)],capture_output=True)
    assert rejected.returncode == 2 and not rejected.stdout and not other.exists()
