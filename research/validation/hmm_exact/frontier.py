"""Descriptive HMM fee-sweep and turnover–Sharpe frontier diagnostics.

The caller owns fitting and must re-execute the same economic account with the
requested fee as its execution cost. This module never subtracts a fee from a
previously computed return series. Discrete fee brackets are not root estimates.
"""
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from math import isfinite
from numbers import Real
from typing import Any


def _number(value: Any, name: str):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f'{name} must be numeric or unavailable')
    number = float(value)
    return number if isfinite(number) else None


def _key(value: Any, name='arm_key'):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{name} must be a nonempty string')
    return value


def _turnover(value: Any):
    x = _number(value, 'annual_turnover')
    if x is not None and x < 0:
        raise ValueError('annual_turnover cannot be negative')
    return x


def turnover_sharpe_frontier(points: Sequence[Mapping[str, Any]]):
    """Maximize net Sharpe and minimize annual turnover at one fixed fee/sample.

    Optional uniform fee_bps/contract_id attest input comparability. The caller
    otherwise owns that constraint. Equal numerical points tie: no tie-breaker
    asserts dominance. Undefined/nonfinite metrics do not acquire an invented
    score and cannot dominate finite results.
    """
    for metadata in ('fee_bps', 'contract_id'):
        if any(metadata in x for x in points):
            first = points[0].get(metadata)
            if first is None or any(x.get(metadata) != first for x in points):
                raise ValueError(f'Frontier requires matched {metadata}')
    rows, seen = [], set()
    for point in points:
        key = _key(point.get('arm_key'))
        if key in seen:
            raise ValueError('Duplicate frontier arm')
        seen.add(key)
        turnover = _turnover(point.get('annual_turnover'))
        sharpe = _number(point.get('net_sharpe'), 'net_sharpe')
        rows.append(dict(arm_key=key, annual_turnover=turnover, net_sharpe=sharpe,
                         status='scored' if turnover is not None and sharpe is not None
                         else 'unavailable_metrics', point_frontier=False, dominated_by=[]))

    scored = [r for r in rows if r['status'] == 'scored']
    for item in scored:
        lower = item['annual_turnover']
        higher = item['net_sharpe']
        item['dominated_by'] = sorted(
            p['arm_key'] for p in scored if p is not item
            and p['annual_turnover'] <= lower and p['net_sharpe'] >= higher
            and (p['annual_turnover'] < lower or p['net_sharpe'] > higher)
        )
        item['point_frontier'] = not item['dominated_by']
    return rows


def _dates(snapshot):
    sessions = snapshot.get('dates')
    if isinstance(sessions, (str, bytes)) or sessions is None:
        raise ValueError('Replay must report a sequence of scored sessions')
    try:
        values = tuple(sessions)
        # Canonical strings make equality independent of container type.
        names = tuple(x.isoformat() if isinstance(x, date) else x for x in values)
        if not all(isinstance(x, str) and date.fromisoformat(x).isoformat() == x for x in names):
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ValueError('Invalid replay session label; expected ISO dates') from exc
    if not names or any(a >= b for a,b in zip(names,names[1:])):
        raise ValueError('Replay dates must be nonempty, ordered, and unique')
    return names


def _snapshot(raw, requested_fee):
    if not isinstance(raw, Mapping):
        raise ValueError('Replay must return a mapping')
    if 'executed_fee_bps' in raw and _number(raw['executed_fee_bps'], 'executed_fee_bps') != requested_fee:
        raise ValueError('Replay did not apply the requested one-way fee')
    cagr = _number(raw.get('net_cagr'), 'net_cagr')
    if cagr is not None and cagr < -1:
        raise ValueError('CAGR below -100% is invalid for the constrained account')
    metrics = dict(net_cagr=cagr,
                   net_sharpe=_number(raw.get('net_sharpe'), 'net_sharpe'),
                   annual_turnover=_turnover(raw.get('annual_turnover')))
    if 'replay_id' in raw:
        metrics['replay_id'] = _key(raw['replay_id'], 'replay_id')
    if 'executed_fee_bps' in raw:
        metrics['executed_fee_bps'] = requested_fee
    return _dates(raw), _key(raw.get('contract_id'), 'contract_id'), metrics


def _break_even(fees, estimates, turnover, objective):
    """List exact zero nodes and adjacent signed intervals; no extrapolation."""
    zeros = [fee for fee,x in zip(fees,estimates) if x == 0]
    crossings = []
    for f,g,a,b in zip(fees,fees[1:],estimates,estimates[1:]):
        if a is None or b is None:
            continue
        if a < 0 < b or b < 0 < a:
            crossings.append(dict(
                lower_bps=f, upper_bps=g, lower_value=a, upper_value=b,
                direction='above_to_below' if a > 0 else 'below_to_above',
            ))
    finite = [v for v in estimates if v is not None]
    complete = len(finite) == len(fees)
    zero_turnover = all(t is not None and t == 0 for t in turnover)
    if not finite:
        status = 'unavailable'
    elif zero_turnover:
        status = 'no_turnover'
    elif zeros or crossings:
        status = ('exact_grid_zeros_and_sign_changes' if zeros and crossings else
                  'exact_grid_zeros' if zeros else 'bracketed_grid_sign_change')
    elif not complete:
        status = 'unresolved_missing_grid_values'
    elif all(v > 0 for v in finite):
        status = 'above_zero_on_registered_grid'
    elif all(v < 0 for v in finite):
        status = 'below_zero_on_registered_grid'
    else:
        raise AssertionError('Complete finite signed sequence was not classified')
    increases = [dict(lower_bps=f, upper_bps=g)
                 for f,g,a,b in zip(fees,fees[1:],estimates,estimates[1:])
                 if a is not None and b is not None and b > a]
    return dict(objective=objective,status=status, exact_zero_bps=zeros,
                adjacent_sign_change_brackets=crossings,
                missing_fee_bps=[fee for fee,v in zip(fees,estimates) if v is None],
                adjacent_upward_steps=increases, interpolated_root_bps=None)


def analyze_fee_grid(arm_key: str, fees_bps: Sequence[Real],
                     replay: Callable[[str, float], Mapping[str, Any]],
                     *, baseline_key: str | None = None):
    """Execute each registered fee separately and report observed net Sharpe and CAGR brackets.

    callback(arm_key, fee_bps) returns direct net_cagr, net_sharpe, annual_turnover,
    consumed chronological dates and a fee-neutral contract_id. The optional
    executed_fee_bps must agree if present. The contract_id identifies common
    sample and economic conditions, not the challenger or its fee.
    """
    arm_key = _key(arm_key)
    if baseline_key is not None:
        baseline_key = _key(baseline_key, 'baseline_key')
        if arm_key == baseline_key:
            raise ValueError('The challenger and matched baseline must be distinct')
    fees = tuple(_number(fee, 'fee_bps') for fee in fees_bps)
    if (len(fees) < 2 or any(f is None or f < 0 for f in fees)
            or any(a >= b for a,b in zip(fees,fees[1:]))):
        raise ValueError('Require at least two sorted, distinct finite nonnegative fees')

    contract = sessions = None
    rows = []
    used_ids = set()
    for fee in fees:
        row = dict(fee_bps=fee, net_cagr_gap=None, net_sharpe_gap=None)
        for key in ((arm_key,) if baseline_key is None else (arm_key,baseline_key)):
            actual_dates, economic_contract, net = _snapshot(replay(key,fee),fee)
            if contract is None:
                contract, sessions = economic_contract, actual_dates
            if economic_contract != contract or actual_dates != sessions:
                raise ValueError('Fee replays have unmatched economic contracts or scored dates')
            # When a provider supplies run IDs, require unique realizations;
            # identical holdings/results are still legitimate for unlike fees.
            if 'replay_id' in net:
                if net['replay_id'] in used_ids:
                    raise ValueError('A replay ID was reused for distinct fee/arm invocations')
                used_ids.add(net['replay_id'])
            if key == arm_key:
                row.update(net)
            else:
                row['baseline'] = net
                a, b = row['net_cagr'], net['net_cagr']
                if a is not None and b is not None:
                    row['net_cagr_gap'] = a-b
                x, y = row['net_sharpe'], net['net_sharpe']
                if x is not None and y is not None:
                    row['net_sharpe_gap'] = x-y
        rows.append(row)

    turns = [r['annual_turnover'] for r in rows]
    absolute = _break_even(fees,[r['net_cagr'] for r in rows],turns,'candidate_net_cagr_zero')
    sharpes = _break_even(fees,[r['net_sharpe'] for r in rows],turns,'candidate_net_sharpe_zero')
    relative = relative_sharpe = None
    if baseline_key is not None:
        both_turns = [None if c is None or b['annual_turnover'] is None else c+b['annual_turnover']
                      for c,b in zip(turns,(r['baseline'] for r in rows))]
        relative = _break_even(fees,[r['net_cagr_gap'] for r in rows],both_turns,
                               'candidate_net_cagr_minus_matched_baseline_zero')
        relative_sharpe = _break_even(fees,[r['net_sharpe_gap'] for r in rows],both_turns,
                                      'candidate_net_sharpe_minus_matched_baseline_zero')
    return dict(arm_key=arm_key, baseline_key=baseline_key, contract_id=contract,
                dates=list(sessions), fee_rows=rows, absolute_break_even=absolute,
                relative_break_even=relative, sharpe_break_even=sharpes,
                relative_sharpe_break_even=relative_sharpe)
