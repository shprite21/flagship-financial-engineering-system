"""Frozen decision adapter for the pre-registered NSE cash study. No deployment or data fetch."""
import numpy as np
import pandas as pd

from backtesting import BacktestConfig
from data.models import MarketDataBundle
from portfolio import AllocationConfig
from portfolio.persistence import active_inverse_volatility
from research.pipeline import PortfolioDecision, ResearchPipeline
from risk import RiskConfig
from risk.persistence import downscale
from strategies.momentum.persistence import PersistentBlocks

PROTOCOL = "5959a455249297fbbf2765ca4d7ca7eaedd05bbdfbf82a364a6da6ef11afa9b0"
ROSTER = ("ADANIPORTS.NS", "ASIANPAINT.NS", "AXISBANK.NS", "BAJAJ-AUTO.NS", "BAJAJFINSV.NS",
          "BAJFINANCE.NS", "BHARTIARTL.NS", "BPCL.NS", "BRITANNIA.NS", "CIPLA.NS")


class PersistencePipeline(ResearchPipeline):
    """Keep the research runner and its execution clock, with no generic sizing fallback."""

    def decide(self, bundle: MarketDataBundle) -> PortfolioDecision:
        expected = registered_pipeline(stress=self.backtest_config.transaction_cost_bps == 30)
        if self.component_versions(PROTOCOL) != expected.component_versions(PROTOCOL):
            raise ValueError("Registered settings changed")
        return _persistent_decision(self, bundle)


def registered_pipeline(*, stress: bool = False) -> PersistencePipeline:
    if type(stress) is not bool:
        raise ValueError("Only ordinary or triple-cost stress is registered")
    multiplier = 3 if stress else 1
    return PersistencePipeline(
        [PersistentBlocks(ROSTER)],
        allocation_config=AllocationConfig(lookback=63, gross_leverage=1., long_only=True,
                                           min_weight=0., max_weight=.20),
        risk_config=RiskConfig(volatility_target=.10, volatility_lookback=21, annualization_factor=252,
                               max_leverage_multiplier=1., max_asset_weight=.20, max_gross_exposure=1.,
                               max_net_exposure=1., drawdown_alert=.15),
        backtest_config=BacktestConfig(initial_capital=100000, rebalance_frequency=None,
                                       transaction_cost_bps=10 * multiplier, slippage_bps=5 * multiplier,
                                       execution_lag=1, allow_short=False, drift_between_rebalances=True),
        strategy_budgets={PersistentBlocks.NAME: 1.}, regime_enabled=False,
        portfolio_method="active_inverse_volatility", portfolio_lookback=63)


def _persistent_decision(pipeline: PersistencePipeline, bundle: MarketDataBundle) -> PortfolioDecision:
    calendar = bundle.metadata.get("eligible_closes")
    if (bundle.metadata.get("protocol") != PROTOCOL or bundle.metadata.get("basis") != "causal-unit-adjusted"
            or not isinstance(calendar, pd.DatetimeIndex) or str(calendar.tz) != "UTC"
            or calendar.empty or calendar.hasnans or not calendar.normalize().is_unique
            or not calendar.is_monotonic_increasing
            or set(bundle.ohlcv) != set(ROSTER)
            or any(frame.columns.has_duplicates or "Adj Close" in frame or "Close" not in frame
                   or not frame.index.equals(calendar)
                   for frame in bundle.ohlcv.values())):
        raise ValueError("Require the registered cohort and aligned causal closes on every eligible session")
    signals = pipeline.strategy_pipeline.generate(bundle)
    signal = signals[PersistentBlocks.NAME]
    prices = bundle.close()
    returns = prices.pct_change(fill_method=None)
    if not np.isfinite(returns.iloc[1:].to_numpy()).all():
        raise ValueError("Invalid completed returns")
    sigma, raw, base = active_inverse_volatility(
        returns, signal, pipeline.portfolio_lookback, pipeline.allocation_config.max_weight)
    targets, risk = downscale(base, returns, pipeline.risk_config)
    total = prices.shift(21).div(prices.shift(147)) - 1
    if not np.isfinite(total.iloc[147:].to_numpy()).all():
        raise ValueError("Invalid cumulative return")
    features = {"skipped_block_total": total, "sample_volatility": sigma, "normalized": raw,
                "base": base, "risk": risk}
    return PortfolioDecision(features, pd.Series("disabled", index=prices.index), signals, targets)
