"""Apply a down-only risk multiplier using lagged holdings and completed prior returns."""
import numpy as np
import pandas as pd
from risk import RiskConfig


def downscale(base: pd.DataFrame, returns: pd.DataFrame, config: RiskConfig):
    if (not base.index.equals(returns.index) or not base.columns.equals(returns.columns)
            or config.max_leverage_multiplier != 1 or config.volatility_lookback < 2):
        raise ValueError("Invalid risk clock or amplification policy")
    lagged = (base.shift(1) * returns).sum(axis=1, min_count=len(base.columns))
    sample = lagged.shift(1).rolling(config.volatility_lookback, min_periods=config.volatility_lookback)
    annual = sample.std(ddof=1) * np.sqrt(config.annualization_factor)
    annual = annual.mask(sample.max() == sample.min(), 0.)
    if (np.isinf(lagged.to_numpy()).any()
            or not np.isfinite(annual[sample.count() == config.volatility_lookback].to_numpy()).all()):
        raise ValueError("Invalid portfolio risk estimate")
    scale = (config.volatility_target / annual.where(annual > 0)).clip(upper=1.).fillna(0.)
    targets = base.mul(scale, axis=0).fillna(0.)
    if (not np.isfinite(targets.to_numpy()).all() or (targets < 0).any().any()
            or (targets > config.max_asset_weight).any().any()
            or (targets.sum(axis=1) > min(config.max_gross_exposure, config.max_net_exposure) + 1e-12).any()):
        raise ValueError("Persistence allocation exceeds mandate")
    risk = pd.DataFrame({"base_return": lagged, "annual_volatility": annual, "scale": scale,
                         "target_cash": (1. - targets.sum(axis=1)).clip(lower=0.)})
    return targets, risk
