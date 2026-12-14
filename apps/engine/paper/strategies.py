"""Trusted signal adapters. Custom code never executes inside the service."""
import math
import numpy as np
import pandas as pd
from .models import utc


def terminal(spec, history, actions, holding):
    p = spec.parameters
    symbol = p['symbol']
    bars = history[symbol]
    lookback, slow = int(p['lookback']), int(p['slow'])
    if len(bars) <= max(lookback, slow if p['kind'] == 'SMA crossover' else lookback):
        raise ValueError('Insufficient causal warmup for strategy')
    closes = [b.close for b in bars]
    for action in actions:
        if action.symbol == symbol and action.unit_factor != 1 and utc(action.effective_at) <= utc(bars[-1].end):
            closes = [c / action.unit_factor if utc(b.end) < utc(action.effective_at) else c for b, c in zip(bars, closes)]
    last, window = closes[-1], closes[-lookback:]
    average = sum(window) / len(window)
    kind = p['kind']
    if kind == 'SMA crossover':
        signal = average > sum(closes[-slow:]) / slow
    elif kind == 'RSI mean reversion':
        delta = np.diff(closes[-lookback-1:])
        up, down = np.maximum(delta, 0).mean(), np.maximum(-delta, 0).mean()
        rsi = (50 if up == 0 else 100) if down == 0 else 100 - 100 / (1 + up / down)
        signal = rsi < (55 if holding else 30)
    elif kind == 'Bollinger mean reversion':
        signal = last < (average if holding else average - 2 * float(np.std(window)))
    elif kind == 'Breakout':
        signal = last > (average if holding else max(closes[-lookback-1:-1]))
    elif kind == 'Time-series momentum':
        signal = last > closes[-lookback-1]
    else:
        raise ValueError('Unknown terminal strategy')
    return {symbol: float(p['allocation']) if signal else 0}


def research_versions(cfg, snapshots):
    """Verify the saved parent, then resolve the exact research adapter for each sleeve."""
    if not any(spec.adapter == 'research' for spec in cfg.strategies):
        return {}
    from research.workspace import ResearchRequest, pipeline_for, research_source_hash
    from .storage import digest
    versions = {}
    installed = None
    installed_sources = None
    for i, spec in enumerate(cfg.strategies):
        if spec.adapter != 'research':
            continue
        snapshot = snapshots.get(spec.reference, {})
        source = snapshot.get('source', {})
        if not isinstance(source, dict):
            raise ValueError('Invalid research source evidence')
        if 'component_sources' in source:
            from research.component_sources import component_sources
            if installed_sources is None:
                files = {}
                installed = research_source_hash(files=files)
                installed_sources = component_sources(files)
            if 'components' not in source or digest(installed_sources) != digest(source['component_sources']):
                raise ValueError('Research component sources differ from the installed engine')
        if 'components' not in source:
            continue  # Legacy records carry no component-level attribution.
        installed = installed or research_source_hash()
        if source.get('source_sha256') != installed:
            raise ValueError('Research engine source differs from the installed engine')
        parent = ResearchRequest.model_validate(snapshot.get('request'))
        expected = pipeline_for(parent).component_versions(installed)
        if digest(expected) != digest(source['components']):
            raise ValueError('Saved research component settings or versions differ')
        request = parent.model_dump()
        if spec.research_sleeve:
            selected = [s for s in request['sleeves'] if s['strategy'] == spec.research_sleeve]
            if len(selected) != 1:
                raise ValueError('Unknown frozen research sleeve')
            request['sleeves'] = [{**selected[0], 'budget': 100.0}]
        if request != spec.parameters:
            raise ValueError('Paper research parameters differ from the frozen selection')
        resolved = pipeline_for(ResearchRequest.model_validate(request)).component_versions(installed)
        versions[str(i)] = {stage: row['sha256'] for stage, row in resolved.items()}
    return versions


def targets(spec, history, actions, account):
    if spec.adapter.startswith('custom_'):
        raise ValueError('Custom execution blocked: verified isolated worker is not configured')
    if spec.adapter == 'terminal':
        return terminal(spec, history, actions, account['positions'].get(spec.parameters['symbol'], {}).get('quantity', 0) > 0)
    if spec.adapter == 'allocation':
        return spec.parameters['weights']
    from research.workspace import ResearchRequest, pipeline_for
    from data.models import MarketDataBundle
    request = ResearchRequest.model_validate(spec.parameters)
    frames = {}
    for symbol in request.symbols:
        bars = history.get(symbol)
        if not bars:
            raise ValueError('Missing portfolio history for a frozen instrument')
        rows = []
        for b in bars:
            factor = math.prod(a.unit_factor for a in actions if a.symbol == symbol and a.unit_factor != 1
                               and utc(b.end) < utc(a.effective_at) <= utc(bars[-1].end))
            rows.append({'date': pd.Timestamp(b.end).tz_localize(None),
                         **{k.title(): getattr(b, k) / factor for k in ('open', 'high', 'low', 'close')},
                         'Volume': b.volume * factor})
        frames[symbol] = pd.DataFrame(rows).set_index('date')
    if min(map(len, frames.values())) < max(126, max(s.lookback for s in request.sleeves) + 2):
        raise ValueError('Insufficient portfolio warmup')
    if any(not f.index.equals(next(iter(frames.values())).index) for f in frames.values()):
        raise ValueError('Portfolio history must have aligned complete sessions')
    bundle = MarketDataBundle(ohlcv=frames)
    return pipeline_for(request).decide(bundle).weights.iloc[-1].to_dict()
