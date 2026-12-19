"""Own-price trend persistence over six disjoint blocks with the last block omitted."""
import numpy as np
import pandas as pd

from data.models import MarketDataBundle
from strategies.base import BaseStrategy, StrategyConfig, StrategySignal


class PersistentBlocks(BaseStrategy):
    NAME = "nse-cash-persistent-blocks-v1"
    DAYS = 21
    BLOCKS = 6
    MIN_POSITIVE = 4
    OBSERVATIONS = 148

    def __init__(self, universe):
        super().__init__(StrategyConfig(
            name=self.NAME, universe=list(universe), lookback=self.OBSERVATIONS, long_short=False,
            params={"block": self.DAYS, "blocks": self.BLOCKS, "skip": self.DAYS,
                    "minimum_positive": self.MIN_POSITIVE, "require_positive_total": True}))

    def generate(self, data: MarketDataBundle | pd.DataFrame) -> StrategySignal:
        if isinstance(data, MarketDataBundle):
            # A panel union or sorted reindex must never conceal a missing or reversed session.
            if not data.ohlcv or any(not frame.index.is_monotonic_increasing or
                                     not frame.index.equals(next(iter(data.ohlcv.values())).index)
                                     for frame in data.ohlcv.values()):
                raise ValueError("Misaligned persistence inputs")
            prices = data.close()
        else:
            prices = data
        if (prices.empty or prices.columns.has_duplicates or prices.index.has_duplicates
                or not prices.index.is_monotonic_increasing or prices.index.hasnans
                or set(prices.columns) != set(self.config.universe)
                or len(self.config.universe) != len(prices.columns)):
            raise ValueError("Incomplete or unordered persistence panel")
        values = prices.to_numpy(dtype=float)
        if not np.isfinite(values).all() or (values <= 0).any():
            raise ValueError("Persistence requires complete finite positive prices")
        # Compare endpoints directly: a round-off error in a product cannot turn a tie into a win.
        ends = [prices.shift(i * self.DAYS) for i in range(1, self.BLOCKS + 2)]
        positives = sum((recent > prior).astype(int) for recent, prior in zip(ends, ends[1:]))
        ready = ends[-1].notna()
        eligible = ready & (positives >= self.MIN_POSITIVE) & (ends[0] > ends[-1])
        return StrategySignal(self.NAME, weights=eligible.astype(float), scores=positives.where(ready),
                              metadata={"score": "positive blocks", "weights": "binary long eligibility",
                                        "observations": self.OBSERVATIONS, "skipped_sessions": self.DAYS})
