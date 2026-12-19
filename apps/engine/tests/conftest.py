from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir

import numpy as np
import pandas as pd
import pytest

from data.models import MarketDataBundle


@pytest.fixture()
def synthetic_prices() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2020-01-01", periods=320)
    symbols = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    returns = rng.normal(0.0003, 0.012, size=(len(dates), len(symbols)))
    returns[:, 0] += 0.0004
    returns[:, 1] -= 0.0002
    return pd.DataFrame(100 * np.cumprod(1 + returns, axis=0), index=dates, columns=symbols)


@pytest.fixture()
def synthetic_bundle(synthetic_prices: pd.DataFrame) -> MarketDataBundle:
    rng = np.random.default_rng(123)
    ohlcv = {}
    for symbol in synthetic_prices:
        close = synthetic_prices[symbol]
        ohlcv[symbol] = pd.DataFrame(
            {
                "Open": close.shift(1).fillna(close.iloc[0]),
                "High": close * 1.01,
                "Low": close * 0.99,
                "Close": close,
                "Adj Close": close,
                "Volume": rng.integers(1_000_000, 2_000_000, len(close)),
            },
            index=synthetic_prices.index,
        )
    bundle = MarketDataBundle(ohlcv=ohlcv)
    surprises = pd.DataFrame(0.0, index=synthetic_prices.index, columns=synthetic_prices.columns)
    surprises.iloc[::50] = rng.normal(0, 1, size=(len(surprises.iloc[::50]), len(surprises.columns)))
    bundle.features["earnings_surprise"] = surprises
    return bundle

@pytest.fixture()
def private_nse_tmp_path(tmp_path):
    """Stage only invented NSE private inputs outside the checked-out repository."""
    checkout = Path(__file__).resolve().parents[3]
    if not tmp_path.resolve().is_relative_to(checkout):
        yield tmp_path
        return

    # verify-v2.ps1 makes TMP/TEMP and the pytest base checkout-local.
    # GitHub exposes a separate writable runner root for these private fixtures.
    parents = [os.environ.get("RUNNER_TEMP"), os.environ.get("FES_TEST_EXTERNAL_TEMP")]
    try:
        parents.append(gettempdir())
    except OSError:
        pass
    try:
        parents.append(Path.home())
    except RuntimeError:
        pass
    for parent in parents:
        if parent is None:
            continue
        try:
            resolved = Path(parent).resolve(strict=True)
            if not resolved.is_dir() or resolved.is_relative_to(checkout):
                continue
            directory = TemporaryDirectory(prefix="fes-private-nse-test-", dir=resolved)
        except (OSError, RuntimeError):
            continue
        with directory as folder:
            yield Path(folder)
            return
    pytest.fail("NSE private fixtures require a writable external FES_TEST_EXTERNAL_TEMP")
