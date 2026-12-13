"""Research-to-backtest orchestration pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd

from analytics.tearsheet import PerformanceReport
from backtesting import BacktestConfig, BacktestResult, VectorizedBacktester
from data.features import FeatureEngineer
from data.models import MarketDataBundle
from portfolio import AllocationConfig, RegimeConditionedAllocator
from regime_detection import MarketBreadthRegimeDetector, RegimeEnsemble, VolatilityRegimeClassifier
from regime_detection.base import RegimeResult
from risk import ExposureConstraint, RiskConfig, VolatilityTargeter
from strategies.base import BaseStrategy, StrategySignal
from strategies.library import StrategyPipeline


@dataclass
class PortfolioDecision:
    """Signal and risk outputs before execution or performance measurement."""

    features: dict[str, pd.DataFrame]
    regimes: pd.Series
    signals: dict[str, StrategySignal]
    weights: pd.DataFrame


@dataclass
class ResearchResult(PortfolioDecision):
    """Outputs from a complete research pipeline run."""

    backtest: BacktestResult
    report: PerformanceReport


class ResearchPipeline:
    """Configurable research-to-execution pipeline."""

    def __init__(
        self,
        strategies: list[BaseStrategy],
        allocation_config: AllocationConfig | None = None,
        risk_config: RiskConfig | None = None,
        backtest_config: BacktestConfig | None = None,
        strategy_budgets: dict[str, float] | None = None,
        regime_enabled: bool = True,
        portfolio_method: str = 'signal',
        portfolio_lookback: int = 63,
    ) -> None:
        self.strategy_pipeline = StrategyPipeline(strategies)
        self.allocation_config = allocation_config or AllocationConfig(
            gross_leverage=1.0,
            min_weight=-0.20,
            max_weight=0.20,
        )
        self.risk_config = risk_config or RiskConfig(max_asset_weight=0.20)
        self.backtest_config = backtest_config or BacktestConfig()
        self.strategy_budgets = strategy_budgets
        self.regime_enabled = regime_enabled
        self.portfolio_method = portfolio_method
        self.portfolio_lookback = portfolio_lookback

    def component_versions(self, source_sha256: str) -> dict:
        """Bind resolved stage settings to the archived engine, including shared limits."""
        from evidence.storage import digest
        settings = {
            "signal": {"strategies": [
                {"implementation": type(s).__module__ + "." + type(s).__qualname__, "config": asdict(s.config)}
                for s in self.strategy_pipeline.strategies
            ]},
            "sizing": {"allocation": asdict(self.allocation_config), "method": self.portfolio_method,
                       "lookback": self.portfolio_lookback, "budgets": self.strategy_budgets,
                       "regime_enabled": self.regime_enabled},
            "risk": asdict(self.risk_config),
            "execution": asdict(self.backtest_config),
        }
        return {stage: {"settings": values, "sha256": digest({
            "schema": 1, "stage": stage, "source_sha256": source_sha256, "settings": values
        })} for stage, values in settings.items()}

    def decide(self, bundle: MarketDataBundle) -> PortfolioDecision:
        """Calculate the same constrained targets for research and paper accounts."""

        features = FeatureEngineer().build(bundle)
        prices = bundle.close()
        returns = prices.pct_change().fillna(0.0)
        regimes = self._detect_regimes(prices, returns)
        signals = self.strategy_pipeline.generate(bundle)
        blended = StrategyPipeline.weighted_blend(signals, self.strategy_budgets)
        from portfolio.weighting import weight_signals
        weighted = weight_signals(blended.weights, returns, self.portfolio_method,
                                  self.allocation_config, self.portfolio_lookback)
        allocated = RegimeConditionedAllocator(self.allocation_config).allocate(
            weighted,
            regimes if self.regime_enabled else pd.Series(1, index=prices.index),
        )
        constrained = ExposureConstraint(self.risk_config).apply(allocated.weights)
        targeted = VolatilityTargeter(self.risk_config).scale_weights(constrained, returns)
        # Volatility scaling must never undo the mandate's hard exposure limits.
        targeted = ExposureConstraint(self.risk_config).apply(targeted)
        return PortfolioDecision(features, regimes, signals, targeted)

    def run(self, bundle: MarketDataBundle) -> ResearchResult:
        """Simulate the portfolio decisions and measure performance."""
        decision = self.decide(bundle)
        backtest = VectorizedBacktester(self.backtest_config).run(bundle.close(), decision.weights)
        report = PerformanceReport.from_backtest(backtest, decision.regimes)
        return ResearchResult(
            features=decision.features,
            regimes=decision.regimes,
            signals=decision.signals,
            weights=decision.weights,
            backtest=backtest,
            report=report,
        )

    @staticmethod
    def _detect_regimes(prices: pd.DataFrame, returns: pd.DataFrame) -> pd.Series:
        volatility = VolatilityRegimeClassifier().fit_predict(returns.mean(axis=1).to_frame("returns"))
        # Volatility labels are low/medium/high; ensemble labels are
        # defensive/neutral/constructive. High volatility is defensive.
        risk_state = RegimeResult(labels=2 - volatility.labels)
        breadth = MarketBreadthRegimeDetector(moving_average_window=100).fit_predict(prices)
        ensemble = RegimeEnsemble(weights={"volatility": 0.6, "breadth": 0.4}).combine(
            {"volatility": risk_state, "breadth": breadth}
        )
        return ensemble.labels
