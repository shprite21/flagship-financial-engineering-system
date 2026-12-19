"""Offline, conditional quality checks for synthetic or authorized local daily option report marks."""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import exp
from pathlib import Path
from typing import Literal, TYPE_CHECKING

from pydantic import Field, TypeAdapter, model_validator

from data.index_chain import Digest, Instant, Record
from evidence.storage import canonical, digest
from qresearch.index_options import invert

if TYPE_CHECKING:
    from data.nse_fo_daily import DailyArchive

YEAR = 365 * 86_400
IST = timedelta(hours=5, minutes=30)
VERSION = 'nifty-eod-mark-quality-v1'
EPS = 1e-9  # comparisons at price scale, not a market tolerance
LIMITS = (
    'End-of-day report fields are not timed bid/ask, executable premiums, fills, or live data.',
    'Close and settlement are independent bases. A settlement field is not proof of final exercise.',
    'Reported underlying, marks and assumed carry/valuation convention need not be synchronous.',
    'Discrepancies are conditional quality flags, never evidence of tradable arbitrage.',
    'No IV interpolation, strategy signal, margin, broker connectivity or order authorization.',
)


class ExpiryTerms(Record):
    expiry: date
    valuation_at: Instant
    expires_at: Instant
    known_at: Instant
    rate: float = Field(ge=-.2, le=.5)
    dividend: float = Field(ge=-.2, le=.5)
    assumption: Digest

    @model_validator(mode='after')
    def check(self):
        if (self.expires_at + IST).date() != self.expiry or self.expires_at <= self.valuation_at:
            raise ValueError('Expiry date/clock mismatch or nonpositive stated tenor')
        if (self.expires_at - self.valuation_at).total_seconds() > 10 * YEAR:
            raise ValueError('ACT/365F tenor outside pricing domain')
        return self


class MarkQualityRequest(Record):
    protocol: Literal['nifty-eod-mark-quality-request-v1'] = 'nifty-eod-mark-quality-request-v1'
    session: date
    cutoff: Instant
    source_archive: Digest
    basis: Literal['close', 'settlement']
    per_mark_tolerance_paise: int = Field(ge=0, le=10_000)
    terms: tuple[ExpiryTerms, ...] = Field(max_length=100)

    @model_validator(mode='after')
    def check(self):
        if len({x.expiry for x in self.terms}) != len(self.terms):
            raise ValueError('Duplicate expiry assumptions')
        if any((x.valuation_at + IST).date() != self.session for x in self.terms):
            raise ValueError('Valuation convention must fall on the report session in IST')
        return self


def _years(terms):
    return (terms.expires_at - terms.valuation_at).total_seconds() / YEAR


def _model(mark, level, strike, side, t, rate, dividend, tolerance):
    discount = exp(-rate * t)
    prepaid = level * exp(-dividend * t)
    call = side == 'CE'
    floor = max((prepaid - strike * discount) * (1 if call else -1), 0.)
    cap = prepaid if call else strike * discount
    discrepancy = mark < floor - tolerance - EPS or mark > cap + tolerance + EPS
    result = invert(mark, level, strike, t, rate, dividend, side)
    return dict(
        lower_bound=floor, upper_bound=cap, bound_discrepancy=discrepancy,
        iv_status=result.status, iv=result.iv, model_residual=result.residual,
        greeks=None if result.model is None else {
            'delta_per_index_point': result.model.delta,
            'gamma_per_index_point_squared': result.model.gamma,
            'theta_per_calendar_day': result.model.theta_day,
            'vega_per_vol_pct_point': result.model.vega_pct,
            'rho_per_rate_pct_point': result.model.rho_pct,
        },
    )


def _mark(row, basis):
    if basis == 'close':
        if row.volume == 0:
            return None, 'zero_report_volume'
        value = row.close_paise
    else:
        value = row.settlement_paise
    if value is None or value <= 0:
        return None, f'{basis}_missing_or_nonpositive'
    return value, None


def _ladder(entries, discount, tolerance):
    """One-expiry strike constraints with explicit allowance for each mark's error."""
    screens = []
    for side in ('CE', 'PE'):
        eligible = sorted((x for x in entries if x['side'] == side and x['used_mark_paise'] is not None),
                          key=lambda x: x['strike_paise'])
        sign = -1 if side == 'CE' else 1
        for left, right in zip(eligible, eligible[1:]):
            strike_width = (right['strike_paise'] - left['strike_paise']) / 100
            oriented = sign * (right['used_mark_paise'] - left['used_mark_paise']) / 100
            if oriented < -2 * tolerance - EPS or oriented > discount * strike_width + 2 * tolerance + EPS:
                screens.append(dict(side=side, constraint='vertical',
                                    strikes_paise=[left['strike_paise'], right['strike_paise']],
                                    observed_points=oriented, limit_points=discount * strike_width))
        for left, middle, right in zip(eligible, eligible[1:], eligible[2:]):
            weight = (middle['strike_paise'] - left['strike_paise']) / (right['strike_paise'] - left['strike_paise'])
            chord = (1 - weight) * left['used_mark_paise'] + weight * right['used_mark_paise']
            excess = (middle['used_mark_paise'] - chord) / 100
            if excess > 2 * tolerance + EPS:
                screens.append(dict(side=side, constraint='convexity',
                                    strikes_paise=[left['strike_paise'],middle['strike_paise'],right['strike_paise']],
                                    observed_points=excess, limit_points=0.))
    return screens


def assess(archive: DailyArchive, request: MarkQualityRequest):
    if request.session != archive.session or request.source_archive != archive.archive:
        raise ValueError('Request must name the same source archive and session')
    if archive.classification not in {'synthetic-fixture', 'private-retrospective'}:
        raise ValueError('Unsupported normalized archive classification')
    if (archive.classification == 'private-retrospective'
            and 'retrospective-research' not in archive.allowed_purposes):
        raise ValueError('Normalized archive is not authorized for retrospective research')
    tolerance = request.per_mark_tolerance_paise / 100
    base = dict(
        protocol=VERSION, classification=archive.classification,
        execution='disabled', eligible_for_signals=False, eligible_for_fill_labels=False,
        basis=request.basis, per_mark_tolerance_paise=request.per_mark_tolerance_paise,
        session=request.session.isoformat(), cutoff=request.cutoff.isoformat(),
        source_archive=request.source_archive, limits=LIMITS,
    )
    if archive.received > request.cutoff:
        # Do not expose the observation count, actual receipt, rows or later terms in this projection.
        return dict(**base, status='archive_not_known', report=None)

    batches = defaultdict(list)
    seen = set()
    for row in archive.rows:
        if row.kind != 'IDO':
            continue
        key = (row.expiry, row.strike_paise, row.side)
        if key in seen or row.strike_paise is None or row.strike_paise <= 0 or row.side not in ('CE','PE'):
            raise ValueError('Normalized archive contains ambiguous option identity')
        if row.underlying_paise <= 0:
            raise ValueError('Normalized archive lacks a positive underlying')
        seen.add(key)
        batches[row.expiry].append(row)

    expiries, totals = [], Counter()
    by_expiry = {x.expiry: x for x in request.terms if x.known_at <= request.cutoff}
    for expiry, rows in sorted(batches.items()):
        choices = sorted(rows, key=lambda x: (x.strike_paise, x.side))
        assumptions = by_expiry.get(expiry)
        underlyings = {r.underlying_paise for r in choices}
        underlying = next(iter(underlyings)) if len(underlyings) == 1 else None
        if expiry <= request.session:
            terms_failure = 'same_session_or_expired'
        elif assumptions is None:
            terms_failure = 'expiry_terms_unavailable'
        elif assumptions.known_at > assumptions.valuation_at:
            terms_failure = 'terms_known_after_valuation'
        elif request.cutoff < assumptions.valuation_at:
            terms_failure = 'valuation_after_cutoff'
        elif underlying is None:
            terms_failure = 'inconsistent_reported_underlying'
        else:
            terms_failure = None
        t = _years(assumptions) if terms_failure is None else None
        model_args = (t, assumptions.rate, assumptions.dividend, tolerance) if t is not None else None
        pairs, marks = defaultdict(dict), []
        for row in choices:
            mark, reason = _mark(row, request.basis)
            model = None
            if mark is not None and model_args is not None:
                t, rate, dividend, tol = model_args
                model = _model(mark/100, underlying/100, row.strike_paise/100, row.side, t, rate, dividend, tol)
            mark_row = dict(contract_id=row.contract_id, instrument_version=row.instrument_version,
                            strike_paise=row.strike_paise, side=row.side, report_volume=row.volume,
                            used_mark_paise=mark, mark_exclusion=reason, model=model)
            marks.append(mark_row)
            pairs[row.strike_paise][row.side] = mark_row
            totals['option_rows'] += 1
            totals['marked_rows'] += mark is not None
            totals['iv_rows'] += model is not None and model['iv_status'] == 'ok'
            totals['bound_flags'] += model is not None and model['bound_discrepancy']
        ladder = []
        if model_args is not None:
            t, rate, dividend, tol = model_args
            discount = exp(-rate * t)
            forward = (underlying / 100) * exp((rate - dividend) * t)
            ladder = _ladder(marks, discount, tol)
            totals['ladder_flags'] += len(ladder)
        comparisons = []
        for strike, legs in sorted(pairs.items()):
            residual = implied = theory = observed = flag = None
            if set(legs) != {'CE', 'PE'}:
                status = 'counterpart_missing'
            elif any(m['used_mark_paise'] is None for m in legs.values()):
                status = 'counterpart_has_no_mark'
            elif terms_failure is not None:
                status = terms_failure
            else:
                status = 'conditional_comparison'
                observed = (legs['CE']['used_mark_paise'] - legs['PE']['used_mark_paise']) / 100
                theory = discount * (forward - strike / 100)
                residual = observed - theory
                implied = strike / 100 + observed / discount
                flag = abs(residual) > 2 * tolerance + EPS
                totals['compared_pairs'] += 1
                totals['parity_flags'] += flag
            totals['strike_groups'] += 1
            comparisons.append(dict(strike_paise=strike, status=status, observed_call_minus_put=observed,
                                    model_call_minus_put=theory, residual_points=residual,
                                    parity_implied_forward_points=implied, discrepancy=flag))
        expiries.append(dict(
            expiry=expiry.isoformat(), report_underlying_paise=underlying,
            model_terms=None if terms_failure else assumptions.model_dump(mode='json'),
            terms_exclusion=terms_failure, years_act365f=t, strikes=comparisons, option_marks=marks,
            ladder_discrepancies=ladder))
    names = ('option_rows','marked_rows','iv_rows','bound_flags','ladder_flags',
             'strike_groups','compared_pairs','parity_flags')
    return dict(**base, status='report_observed',
                report=dict(received=archive.received.isoformat(), totals={n:totals[n] for n in names},
                            expiries=expiries))


def artifact(result):
    return dict(id=digest(result), result=result)


def _read(path, maximum):
    path = Path(path)
    if str(path).startswith(('//', chr(92)*2)) or path.is_symlink() or not path.is_file():
        raise ValueError('Expected regular local input')
    with path.open('rb') as stream:
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError('Study input exceeds byte bound')
    return data


def _write_stdout(value):
    # Canonical CLI receipts must not inherit the Windows text stream's CRLF translation.
    sys.stdout.buffer.write((canonical(value) + "\n").encode("utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('normalized_export', help='Private local independent normalized daily export')
    parser.add_argument('request', help='Local cutoff and valuation terms JSON')
    parser.add_argument('--source-file', type=Path)
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--rights', type=Path)
    parser.add_argument('--approved-rights-id')
    parser.add_argument('--verification-as-of')
    parser.add_argument('--private-result', type=Path)
    args = parser.parse_args(argv)
    from data import nse_fo_daily
    from qresearch import index_options, options
    try:
        request = MarkQualityRequest.model_validate_json(_read(args.request, 100_000))
        normalized = _read(args.normalized_export, nse_fo_daily.MAX_PACKAGE)
        archive = nse_fo_daily.checked_export(normalized)
        private = archive.classification == 'private-retrospective'
        restricted = (args.source_file, args.receipt, args.rights, args.approved_rights_id,
                      args.verification_as_of, args.private_result)
        if private:
            if not all(restricted):
                raise ValueError('Private original, receipt, approval and private destination required')
            verify_at = TypeAdapter(Instant).validate_json(json.dumps(args.verification_as_of))
            if verify_at < request.cutoff or str(args.private_result).startswith(('//', chr(92)*2)):
                raise ValueError('Verify current private rights and use a local destination')
            archive = nse_fo_daily.replay_export(
                normalized, args.source_file, nse_fo_daily.load_receipt(args.receipt), args.rights,
                approved_rights_id=args.approved_rights_id, as_of=verify_at,
            )
        elif any(restricted):
            raise ValueError('Synthetic CLI does not accept private inputs')
        result = assess(archive, request)
        result['source_sha256'] = {
            path.name: digest(path.read_bytes())
            for path in (Path(__file__), Path(nse_fo_daily.__file__),
                         Path(index_options.__file__), Path(options.__file__))
        }
        if result['report'] is not None:
            result['normalized_export_sha256'] = digest(normalized)
        package = artifact(result)
        if private:
            out = (canonical(package) + '\n').encode()
            fd = os.open(args.private_result, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(out)
            _write_stdout(dict(id=package['id'], status=result['status'], execution='disabled',
                               private_result_written=True))
        else:
            _write_stdout(package)
    except (ValueError, OSError, RecursionError):
        # Exceptions can contain input values or private local paths.
        parser.exit(2, 'Invalid, missing or incompatible local end-of-day study inputs.\n')


if __name__ == '__main__':
    main()
