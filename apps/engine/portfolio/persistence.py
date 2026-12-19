"""Normalize inverse volatility only over eligible positive-risk names, then retain cap residual as cash."""
import numpy as np
import pandas as pd

from strategies.base import StrategySignal


def active_inverse_volatility(returns: pd.DataFrame, signal: StrategySignal, lookback: int, cap: float):
    if (not returns.index.equals(signal.weights.index) or not returns.columns.equals(signal.weights.columns)
            or signal.scores is None or not signal.scores.index.equals(returns.index)
            or not signal.scores.columns.equals(returns.columns)
            or not 0 < cap <= 1 or lookback < 2):
        raise ValueError("Invalid active allocation settings or mismatched panel")
    sample = returns.rolling(lookback, min_periods=lookback)
    sigma = sample.std(ddof=1)
    # A constant window has zero volatility even if rolling moment updates left a residual.
    sigma = sigma.mask(sample.max() == sample.min(), 0.)
    if not np.isfinite(sigma.iloc[lookback:].to_numpy()).all():
        raise ValueError("Invalid rolling risk estimate")
    positive = sigma.where((signal.weights > 0) & (sigma > 0))
    # A common scale leaves the ratios unchanged and avoids overflowing the reciprocal.
    inverse = positive.rdiv(positive.min(axis=1), axis=0)
    total = inverse.sum(axis=1, min_count=1)
    normalized = inverse.div(total, axis=0).fillna(0.)
    ready = signal.scores.notna().all(axis=1) & sigma.notna().all(axis=1)
    base = normalized.clip(upper=cap)
    base.loc[~ready] = np.nan
    if not np.isfinite(base.loc[ready].to_numpy()).all():
        raise ValueError("Nonfinite persistence allocation")
    return sigma, normalized, base
