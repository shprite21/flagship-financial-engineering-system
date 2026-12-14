"""Offline trend and reversal fixtures. No provider or broker is contacted."""
from math import sqrt
from statistics import mean, stdev
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from apps import research_api
from data.models import MarketDataBundle
from paper import api
from paper.models import Deployment
from paper.service import PaperService
from research.workspace import ResearchRequest, pipeline_for, research_source_hash, clean_json


def mandate():
    # Mock a completed provider-shaped job only inside this isolated paper fixture.
    return ResearchRequest(name='Artificial reversal', data_mode='yahoo', symbols=['A', 'B'],
        hypothesis='Short and long trends disagree after a reversal.', initial_capital=100000,
        rebalance='daily', portfolio_method='inverse_volatility', portfolio_lookback=20,
        sleeves=[dict(strategy='time_series_momentum', budget=65, lookback=63),
                 dict(strategy='moving_average_trend', budget=35, lookback=20)])


def deployment(request, mode='funded'):
    base = dict(name=request.name, adapter='research', reference='fixture')
    strategies = [dict(**base, parameters={'lookback': 999})]
    if mode == 'funded':
        strategies = [dict(**base, budget=.65, research_sleeve='time_series_momentum'),
                      dict(**base, budget=.35, parameters={'paper_sleeve': 'moving_average_trend'})]
    return Deployment(name=request.name, mode=mode, strategies=strategies, universe=['B', 'A'],
        capital=request.initial_capital, market='US', currency='USD', provider='fixture',
        max_asset_weight=request.max_asset_weight, commission_bps=request.commission_bps,
        slippage_bps=request.slippage_bps, rebalance=request.rebalance, drawdown_limit=request.drawdown_limit)


def fixture_prices(closes=None):
    days = pd.bdate_range('2024-01-02', periods=len(closes['A']) if closes is not None else 143)
    trend = np.arange(len(days))
    reversal = trend - 2 * np.maximum(0, trend - 119) + .3 * np.sin(trend)
    frames, bars, sessions = {}, [], []
    for symbol, sign in [('A', 1), ('B', -1)]:
        close = closes[symbol] if closes is not None else 100 + sign * reversal * .25
        frames[symbol] = pd.DataFrame(dict(Open=close-.1, High=close+1, Low=close-1,
            Close=close, Volume=1000000), index=days)
    for day in days:
        date = day.date().isoformat()
        start, end = date + 'T14:30:00+00:00', date + 'T21:00:00+00:00'
        sessions.append(dict(date=date, open=start, close=end,
            settlement=(day + pd.Timedelta(days=1)).date().isoformat() + 'T14:30:00+00:00'))
        for symbol, frame in frames.items():
            bars.append(dict(symbol=symbol, start=start, end=end, session=date,
                received_at=date+'T21:01:00+00:00',
                **{name.lower(): float(v) for name, v in frame.loc[day].items()}))
    return frames, bars, sessions


def reversal_reference(closes, method):
    """Scalar reference for this two-asset, uncapped, regime-neutral test mandate."""
    returns = {s: [0.] + [b / a - 1 for a, b in zip(p, p[1:])] for s, p in closes.items()}

    def allocation(day):
        scores = {}
        for s, series in returns.items():
            # Yesterday's return shock triggers entry. Sizing includes today's close.
            window = series[day-20:day]
            z = (window[-1] - mean(window)) / stdev(window)
            vol = stdev(series[day-19:day+1]) if method == 'inverse_volatility' else 1.
            scores[s] = 1 / vol if z <= -1.5 else 0.
        return {s: v / (sum(scores.values()) or 1.) for s, v in scores.items()}

    today = len(closes['A']) - 1
    pnl = []
    for day in range(today-21, today):
        previous = allocation(day-1)
        pnl.append(sum(previous[s] * r[day] for s, r in returns.items()))
    scale = .01 / (sqrt(252) * stdev(pnl))
    assert 0 < scale < 1
    raw = allocation(today)
    return raw, {s: w * scale for s, w in raw.items()}


@pytest.mark.parametrize('method', ['equal', 'inverse_volatility'])
def test_reversal_prefixes_and_restart(tmp_path, monkeypatch, method):
    request = ResearchRequest(**{**mandate().model_dump(), 'portfolio_method': method,
        'regime_enabled': False, 'volatility_target': .01, 'max_asset_weight': 1.,
        'sleeves': [dict(strategy='mean_reversion', budget=100, lookback=20)]})
    # The final decision requires a known next session, without its bars.
    days = np.arange(144)
    closes = {s: 100 * np.cumprod(1 + amplitude * np.where(days % 10 == 8, -.04,
              np.where(days % 10 == 0, .02, .002 * np.sin(days))))
              for s, amplitude in [('A', 1.), ('B', 2.)]}
    frames, bars, sessions = fixture_prices(closes)
    pipeline = pipeline_for(request)
    digest = research_source_hash()
    source = dict(source='artificial offline fixture', source_sha256=digest,
                  components=clean_json(pipeline.component_versions(digest)))
    job = dict(status='completed', request=request.model_dump(), snapshot_sha256='a'*64,
               decision={'status': 'paper_candidate'},
               result=dict(provenance=source, paper_candidate_eligible=True))
    monkeypatch.setattr(research_api, 'workspace', lambda: SimpleNamespace(get=lambda _: job))
    feed = dict(provider='fixture', market='US', interval='1d', price_basis='raw',
                source='artificial offline fixture', calendar_version='test', rules_version='test',
                sessions=sessions)

    def advance(count):
        at = bars[2*count-1]['received_at']
        feed.update(bars=bars[:2*count], generated_at=at, actions_complete_through=at)

    def reopen():
        return PaperService(tmp_path, lambda cfg: feed, lambda: feed['generated_at'])

    advance(138)
    paper = reopen()
    monkeypatch.setattr(api, 'service', lambda: paper)
    key = api.create(deployment(request, 'combined'))['id']
    api.control(key, api.Control(action='activate'))
    for count in range(139, 144):
        advance(count)
        raw, expected = reversal_reference({s: p[:count].tolist() for s, p in closes.items()}, method)
        decision = pipeline.decide(MarketDataBundle(ohlcv={s: f.iloc[:count] for s, f in frames.items()}))
        assert decision.weights.iloc[-1].to_dict() == pytest.approx(expected, abs=1e-12)
        paper.process(key)
        state = paper.get(key)
        assert state['status'] == 'active' and not state['exceptions']
        account = state['accounts']['0']
        assert account['targets'] == pytest.approx(expected, abs=1e-12)
        if count == 140:
            assert raw['A'] == pytest.approx(.5 if method == 'equal' else 2/3)
            qty = {s: int(100000 * w / closes[s][139]) for s, w in expected.items()}
            assert min(qty.values()) > 0
            assert {o['symbol']: o['quantity'] for o in account['orders']} == qty
            assert not account['fills']
            paper = reopen()
        else:
            assert sum(expected.values()) == 0
        if count == 141:
            assert len(account['fills']) == 2
            cash = 100000.
            for fill in account['fills']:
                s = fill['symbol']
                price = (closes[s][140] - .1) * 1.0003
                assert fill['market_at'] == sessions[140]['open']
                assert fill['quantity'] == qty[s]
                assert fill['price'] == pytest.approx(price)
                cash -= qty[s] * price * 1.0002
            assert account['cash'] == pytest.approx(cash)
        if count >= 142:
            assert len(account['fills']) == 4
            for s in qty:
                assert account['positions'][s]['quantity'] == account['positions'][s]['cost'] == 0
            proceeds = sum(q * (closes[s][141] - .1) * .9997 * .9998 for s, q in qty.items())
            assert account['nav'] == pytest.approx(cash + proceeds)
            assert account['cash'] == pytest.approx(cash if count == 142 else cash + proceeds)
            assert bool(account['unsettled']) == (count == 142)


def test_research_versions_reject_changed_parameters_and_defaults_survive_roundtrip(tmp_path):
    from copy import deepcopy
    from research.workspace import code_provenance
    from paper.strategies import research_versions
    data = mandate().model_dump()
    del data['initial_capital'], data['annual_borrow_bps']
    request = ResearchRequest.model_validate(data)
    source = code_provenance(tmp_path, catalogue=True)
    assert source['source_sha256'] == research_source_hash()
    source['components'] = clean_json(pipeline_for(request).component_versions(source['source_sha256']))
    cfg = deployment(request, 'combined')
    cfg.strategies[0].parameters = request.model_dump()
    snapshots = {'fixture':dict(request=request.model_dump(),source=source)}
    versions = research_versions(cfg, snapshots)
    assert versions['0']['execution'] == source['components']['execution']['sha256']
    altered = deepcopy(snapshots)
    altered['fixture']['source']['component_sources']['stages']['risk']['files'].clear()
    with pytest.raises(ValueError, match='component sources'):
        research_versions(cfg, altered)
    for field,value in [('settings',{}),('sha256','0'*64)]:
        altered = deepcopy(snapshots)
        altered['fixture']['source']['components']['risk'][field] = value
        with pytest.raises(ValueError, match='component settings'):
            research_versions(cfg,altered)
    cfg.strategies[0].parameters['volatility_target'] = .25
    with pytest.raises(ValueError, match='frozen selection'):
        research_versions(cfg,snapshots)


@pytest.mark.parametrize('mode', ['funded', 'combined'])
@pytest.mark.parametrize('versioned', [True, False])
def test_freeze_through_next_open_and_ledger(tmp_path, monkeypatch, mode, versioned):
    request = mandate()
    job = dict(status='completed', request=request.model_dump(), snapshot_sha256='a'*64,
               decision={'status': 'paper_candidate'},
               result={'provenance': {'source': 'artificial offline fixture', 'source_sha256': 'b'*64},
                       'paper_candidate_eligible': True})
    if versioned:
        fingerprint = research_source_hash()
        job['result']['provenance'].update(source_sha256=fingerprint,
            components=clean_json(pipeline_for(request).component_versions(fingerprint)))
    read = Mock(return_value=job)
    monkeypatch.setattr(research_api, 'workspace', lambda: SimpleNamespace(get=read))
    frames, bars, sessions = fixture_prices()
    feed = dict(provider='fixture', market='US', interval='1d', price_basis='raw',
                source='artificial offline fixture', calendar_version='test', rules_version='test',
                sessions=sessions)

    def advance(count):
        at = bars[2*count-1]['received_at']
        feed.update(bars=bars[:2*count], generated_at=at, actions_complete_through=at)

    advance(139)
    paper = PaperService(tmp_path, lambda cfg: feed, lambda: feed['generated_at'])
    monkeypatch.setattr(api, 'service', lambda: paper)
    draft = api.create(deployment(request, mode))
    key = draft['id']
    read.assert_called_once_with('fixture')
    assert job['request'] == request.model_dump()
    assert draft['config']['snapshots'] == {'fixture': dict(request=request.model_dump(),
        source=job['result']['provenance'], snapshot_sha256='a'*64,
        review=dict(eligible=True, blocked_gates=[], decision=job['decision']))}
    amounts = [65000, 35000] if mode == 'funded' else [100000]
    assert [a['cash'] for a in draft['accounts'].values()] == amounts
    job['request']['sleeves'][0]['lookback'] = 5
    assert api.readiness(key)['ready']
    if versioned:
        import research.workspace as workspace
        with monkeypatch.context() as changed:
            changed.setattr(workspace, 'research_source_hash', lambda:'d'*64)
            assert not api.readiness(key)['ready']
            with pytest.raises(ValueError, match='Research engine source differs'):
                paper.control(key, 'activate')
    else:
        assert 'research_versions' not in draft['config']
    api.control(key, api.Control(action='activate'))
    advance(140)
    if versioned:
        with monkeypatch.context() as changed:
            changed.setattr(workspace, 'research_source_hash', lambda:'d'*64)
            with pytest.raises(ValueError, match='Research engine source differs'):
                paper.process(key)
            assert paper.get(key)['last_bar'] is None
    paper.process(key)
    decision = api.get(key)
    assert decision['status'] == 'active' and not decision['exceptions']
    for i, strategy in enumerate(decision['config']['spec']['strategies']):
        expected = request
        if mode == 'funded':
            sleeve = request.sleeves[i]
            assert strategy['research_sleeve'] == sleeve.strategy
            expected = ResearchRequest(**{**request.model_dump(),
                'sleeves': [{**sleeve.model_dump(), 'budget': 100}]})
        assert ResearchRequest.model_validate(strategy['parameters']) == expected
        if versioned:
            expected_versions = pipeline_for(expected).component_versions(fingerprint)
            assert draft['config']['research_versions'][str(i)] == {
                stage:version['sha256'] for stage,version in expected_versions.items()}
        weights = pipeline_for(expected).run(MarketDataBundle(
            ohlcv={s: f.iloc[:140].copy() for s, f in frames.items()})).weights.iloc[-1]
        account = decision['accounts'][str(i)]
        assert account['targets'] == pytest.approx(weights.to_dict(), abs=1e-12)
        assert not account['fills'] and account['orders']
        # The 63-day trend is positive only on A. The 5/20 crossover selects only B.
        active = [['A'], ['B']][i] if mode == 'funded' else ['A', 'B']
        assert [o['symbol'] for o in account['orders']] == active
        for order in account['orders']:
            symbol = order['symbol']
            assert order['quantity'] == int(amounts[i] * weights[symbol] / frames[symbol].Close.iloc[139])
            assert order['eligible_session'] == sessions[140]['date']
    advance(141)
    paper.process(key)
    record = api.export(key)
    assert record['config'] == draft['config']
    assert not record['broker_verified']
    from research.survival.service import verify_automated_mandate
    from fastapi import HTTPException
    from copy import deepcopy
    def check(evidence):
        verify_automated_mandate(evidence, 'fixture', request, 'a'*64, job['result']['provenance'])
    if mode == 'funded':
        with pytest.raises(HTTPException):
            check(record['monitoring'])
    else:
        check(record['monitoring'])
        if versioned:
            altered = deepcopy(record['monitoring'])
            altered['config']['snapshots']['fixture']['source']['component_sources'] = {}
            with pytest.raises(HTTPException, match='component sources'):
                check(altered)
            for stage in ('signal','sizing','risk','execution'):
                altered = deepcopy(record['monitoring'])
                altered['config']['research_versions']['0'][stage] = '0'*64
                with pytest.raises(HTTPException, match='component versions'):
                    check(altered)
        for changes in [dict(mode='funded'), dict(capital=90000), dict(slippage_bps=0),
                        dict(commission_bps=0), dict(max_asset_weight=.5), dict(drawdown_limit=.4),
                        dict(rebalance='weekly'), dict(max_gross=.8)]:
            altered = deepcopy(record['monitoring'])
            altered['config']['spec'].update(changes)
            with pytest.raises(HTTPException) as rejected:
                check(altered)
            assert rejected.value.status_code == 422
        for changes in [dict(snapshot_sha256='c'*64), dict(source={})]:
            altered = deepcopy(record['monitoring'])
            altered['config']['snapshots']['fixture'].update(changes)
            with pytest.raises(HTTPException):
                check(altered)
    final = api.get(key)
    comparison = record['monitoring']['latest_weight_comparison']
    assert record['monitoring']['matched_weight_observations'] == 1
    for symbol in request.symbols:
        expected = sum(a['nav'] * decision['accounts'][k]['targets'][symbol]
                       for k, a in final['accounts'].items()) / final['nav']
        assert comparison['targets'][symbol] == pytest.approx(expected)
    assert final['status'] == 'active' and not final['exceptions']
    for i, account in enumerate(final['accounts'].values()):
        assert account['fills'] and account['cash'] >= 0 and account['fees'] > 0
        assert all(f['decision_at'] < f['market_at'] == sessions[140]['open'] for f in account['fills'])
        spent = sum(f['quantity'] * f['price'] + f['fee'] for f in account['fills'])
        assert account['cash'] == pytest.approx(amounts[i] - spent)
        assert account['nav'] == pytest.approx(account['cash'] + sum(
            p['quantity'] * frames[s].Close.iloc[140] for s, p in account['positions'].items()))
    assert final['nav'] == pytest.approx(sum(a['nav'] for a in final['accounts'].values()))
    read.assert_called_once()


@pytest.mark.parametrize('invalid,reason', [('demo', 'Synthetic'), ('missing', 'Unknown saved'),
                                            ('collision', 'different adapter')])
def test_sleeve_selection_cannot_bypass_source_checks(monkeypatch, invalid, reason):
    request = mandate()
    job = dict(status='completed', request=request.model_dump(), result={})
    monkeypatch.setattr(research_api, 'workspace', lambda: SimpleNamespace(get=lambda ref: job))
    cfg = deployment(request)
    if invalid == 'demo':
        job['request']['data_mode'] = 'demo'
    elif invalid == 'missing':
        cfg.strategies[1].research_sleeve = 'absent'
    else:
        cfg.strategies[1].adapter = 'allocation'
    with pytest.raises(ValueError, match=reason):
        api.freeze(cfg)


@pytest.mark.parametrize('eligible,status,reason', [
    (False, 'paper_candidate', '3× trading costs'), (True, 'rejected', 'paper candidate decision'),
    (True, None, 'paper candidate decision')])
def test_funded_draft_cannot_bypass_frozen_review(tmp_path, monkeypatch, eligible, status, reason):
    request = mandate()
    job = dict(status='completed', request=request.model_dump(), decision={'status': status} if status else None,
               result=dict(paper_candidate_eligible=eligible,
                           gates=[] if eligible else [dict(name='3× trading costs', status='blocked')]))
    monkeypatch.setattr(research_api, 'workspace', lambda: SimpleNamespace(get=lambda ref: job))
    _, bars, sessions = fixture_prices()
    at = bars[277]['received_at']
    feed = dict(provider='fixture', market='US', interval='1d', price_basis='raw', generated_at=at,
                actions_complete_through=at, bars=bars[:278], sessions=sessions,
                source='artificial offline fixture', calendar_version='test', rules_version='test')
    paper = PaperService(tmp_path, lambda cfg: feed, lambda: at)
    monkeypatch.setattr(api, 'service', lambda: paper)
    key = api.create(deployment(request))['id']
    job['decision'] = {'status': 'paper_candidate'}
    job['result'].update(paper_candidate_eligible=True, gates=[])
    check = api.readiness(key)
    assert not check['ready'] and len(check['blockers']) == 1 and reason in check['blockers'][0]
    with pytest.raises(ValueError, match=reason):
        paper.control(key, 'activate')
    assert api.get(key)['status'] == 'draft'
