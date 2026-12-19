"""Fixed, paired offline HMM turnover experiment; no data download or deployment."""

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO, TextIOWrapper
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re
from zipfile import BadZipFile, ZipFile

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from .equity_account import simulate_account
from .regimes import RegimeConfig, STRATEGIES, regimes

PROTOCOL = "hmm-turnover-paired-v1"
SOURCE_NAME = "5_Industry_Portfolios_Daily.csv"
SOURCE_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/data_library.html"
ASSETS = ("Cnsmr", "Manuf", "HiTec", "Hlth", "Other")
FIRST, LAST = "20190101", "20251231"
TRAINS = 252
REFIT = 126
FIT_ITERATIONS = 100
BOOTSTRAP_SEED = 6932
BLOCKS = (10, 20, 40)
REPLICATIONS = 1999
# Three prespecified primary reporting families, not a policy optimiser.
COST_MULTIPLIERS = (0, 1, 3)


@dataclass(frozen=True)
class Control:
    name: str
    band: float = 0.0
    min_interval: int = 1
    smoothing: float = 1.0


CONTROLS = (
    Control("daily"),
    Control("band-5pct", band=.05),
    Control("interval-5", min_interval=5),
    Control("smoothing-25pct", smoothing=.25),
    Control("combined", band=.05, min_interval=5, smoothing=.25),
)


def control_targets(raw, start, setting):
    """Use only received prefix targets; a spacing guard is not per-lot holding time."""
    raw = np.asarray(raw, dtype=float)
    if (raw.ndim != 3 or not np.isfinite(raw).all() or not 0 <= start < len(raw)
            or not 0 <= setting.band <= 1 or not 1 <= setting.min_interval <= 126
            or not 0 < setting.smoothing <= 1):
        raise ValueError("Invalid turnover control or raw sleeve weights")
    chosen = np.zeros_like(raw)
    permission = np.zeros(len(raw), dtype=bool)
    held = filtered = np.zeros_like(raw[0])
    last = start - setting.min_interval
    for i in range(start, len(raw)):
        filtered = setting.smoothing * raw[i] + (1 - setting.smoothing) * filtered
        if i - last >= setting.min_interval and np.abs(filtered - held).sum() >= setting.band:
            held = filtered.copy()
            permission[i] = True
            last = i
        chosen[i] = held
    return chosen, permission


def _paired_nav(arm, comparator):
    dates = [x["date"] for x in arm["equity"]]
    if dates != [x["date"] for x in comparator["equity"]]:
        raise ValueError("Paired comparison requires identical eligible dates")
    values = np.array([[x["equity"] for x in account["equity"]] for account in (arm, comparator)]).T
    if not np.isfinite(values).all() or (values <= 0).any():
        return None
    return values[1:] / values[:-1] - 1


def paired_bootstrap(returns, block, *, annual=252, draws=REPLICATIONS, seed=BOOTSTRAP_SEED):
    """Resample paired, circular blocks of adjacent net return dates."""
    x = np.asarray(returns, float)
    if (x.ndim != 2 or x.shape[1] != 2 or not np.isfinite(x).all()
            or not 2 <= block <= len(x) or draws < 99):
        raise ValueError("Insufficient finite paired return observations")
    rng = np.random.default_rng(seed)
    n = len(x)
    lengths = np.full((n + block - 1) // block, block)
    lengths[-1] = n - (len(lengths) - 1) * block
    starts = rng.integers(n, size=(draws, len(lengths)))
    # Recompute each sample mean and volatility from circular block sums.
    # Center before squaring to avoid cancellation for nearly flat returns.
    center = x.mean(axis=0)
    centered = np.concatenate((x - center, x[:block] - center))
    sums = np.vstack((np.zeros((1, 2)), np.cumsum(centered, axis=0)))
    squares = np.vstack((np.zeros((1, 2)), np.cumsum(centered**2, axis=0)))
    totals = (sums[starts + lengths] - sums[starts]).sum(axis=1)
    ss = (squares[starts + lengths] - squares[starts]).sum(axis=1)
    mean = totals / n + center
    vol = np.sqrt(np.maximum(0., (ss - totals**2 / n) / (n - 1)))
    original_vol = x.std(axis=0, ddof=1)
    valid = (vol > 1e-12).all(axis=1)
    paired_mean = (mean[:, 0] - mean[:, 1]) * 10_000
    interval = lambda z: np.quantile(z, [.025, .975]).tolist()
    return {
        "block_sessions": block, "trials": draws, "paired_return_observations": len(x),
        "mean_net_excess_bps_per_session": float((x[:, 0] - x[:, 1]).mean() * 10_000),
        "mean_net_excess_95": interval(paired_mean),
        "delta_sharpe": (float((center[0] / original_vol[0] - center[1] / original_vol[1]) * np.sqrt(annual))
                         if (original_vol > 1e-12).all() else None),
        "delta_sharpe_95": (interval((mean[valid, 0] / vol[valid, 0]
                                      - mean[valid, 1] / vol[valid, 1]) * np.sqrt(annual))
                            if valid.sum() >= .95 * draws else None),
        "valid_delta_sharpe_draws": int(valid.sum()),
    }


def _parse_french(path, pin):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 8_000_000:
        raise ValueError("Expected one bounded local Kenneth French ZIP")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError("Kenneth French ZIP differs from the declared byte pin")
    with ZipFile(BytesIO(raw)) as package:
        if package.namelist() != [SOURCE_NAME] or package.getinfo(SOURCE_NAME).file_size > 8_000_000:
            raise ValueError("Unexpected daily 5-industry archive member")
        with TextIOWrapper(package.open(SOURCE_NAME), encoding="ascii", newline="") as data:
            for line in data:
                if line.strip() == "Average Value Weighted Returns -- Daily":
                    break
            else:
                raise ValueError("Value-weighted daily section missing")
            rows = csv.reader(data, strict=True)
            if tuple(x.strip() for x in next(rows, ())) != ("", *ASSETS):
                raise ValueError("Unexpected five-industry column identity")
            dates, returns, last = [], [], ""
            for row in rows:
                if not row or not row[0].strip():
                    break
                day = row[0].strip()
                if not re.fullmatch(r"[0-9]{8}", day) or day <= last or len(row) != len(ASSETS) + 1:
                    raise ValueError("Duplicate, unordered, or malformed source row")
                last = day
                if not (FIRST <= day <= LAST):
                    continue
                dto = datetime.strptime(day, "%Y%m%d").date()
                try:
                    values = [float(x) for x in row[1:]]
                except ValueError:
                    raise ValueError("Source return value invalid") from None
                if any(not np.isfinite(x) or x in (-99.99, -999) or x <= -100 for x in values):
                    raise ValueError("Selected period contains missing or invalid returns")
                dates.append(dto.isoformat())
                returns.append(values)
    if not dates or not (dates[0].startswith("2019-01") and dates[-1].startswith("2025-12")):
        raise ValueError("Pinned report does not cover the prespecified window")
    result = pd.DataFrame(100 * np.cumprod(1 + np.asarray(returns) / 100, axis=0), columns=ASSETS)
    return result.assign(date=dates)


def synthetic_panel():
    rng = np.random.default_rng(2942)
    n = 500
    regimes_known_to_generator_only = np.repeat([.004, .022, .009, .013], n // 4)
    market = regimes_known_to_generator_only * rng.normal(size=n)
    log_returns = rng.normal(0, .005, (n, len(ASSETS))) + market[:, None] * np.linspace(.5, 1.4, 5)
    prices = pd.DataFrame(100 * np.exp(np.cumsum(log_returns, axis=0)), columns=ASSETS)
    return prices.assign(date=pd.bdate_range("2020-01-01", periods=n).strftime("%Y-%m-%d"))


def _account_summary(result, mask):
    equity = result["equity"]
    values = np.asarray([r["equity"] for r in equity], float)
    nav = {r["date"]: values[i - 1] for i, r in enumerate(equity) if i}
    turnover = sum(abs(t["quantity"]) * t["price"] / nav[t["date"]] for t in result["trades"]
                   if t["accepted"] and nav[t["date"]] > 0)
    gross = np.asarray([r["gross_exposure"] for r in equity], float)
    return {
        **result["metrics"], "effective_decisions": int(mask.sum()),
        "annualized_gross_traded_notional_over_prior_nav": float(252 * turnover / (len(values) - 1)),
        "average_gross_exposure": float((gross / values).mean()) if (values > 0).all() else None,
        "trade_cost_paid": result["metrics"]["commission"] + result["metrics"]["slippage"],
    }


def run(frame, *, synthetic, source_sha256=None):
    dates = frame["date"].tolist()
    prices = frame[list(ASSETS)].to_numpy(float)
    if (not 350 <= len(dates) <= 2000 or dates != sorted(set(dates))
            or not np.isfinite(prices).all() or (prices <= 0).any()):
        raise ValueError("Use unique ordered dates and complete positive prices for the frozen universe")
    if not synthetic and (source_sha256 is None or not re.fullmatch(r"[a-f0-9]{64}", source_sha256)):
        raise ValueError("A governed public-proxy run needs the input file digest")
    config = RegimeConfig(initial_train=TRAINS, refit_every=REFIT, iterations=FIT_ITERATIONS)
    fitted_targets = []
    # Support reproducible comparisons across worker counts and avoid BLAS oversubscription.
    with threadpool_limits(limits=1):
        base = regimes(config, {"assets": list(ASSETS), "synthetic": synthetic, "currency": "USD"}, frame,
                       target_observer=lambda *x: fitted_targets.extend(x))
    dynamic, static = fitted_targets
    start = TRAINS - 1
    accounts = {}
    tables = []
    for multiple in COST_MULTIPLIERS:
        costs = config.model_copy(update={"commission_bps": multiple * config.commission_bps,
                                          "slippage_bps": multiple * config.slippage_bps})
        for rules in CONTROLS:
            for name, which in (("hmm", dynamic), ("static", static)):
                target, mask = control_targets(which, start, rules)
                result = simulate_account(prices, dates, target, STRATEGIES, ASSETS, costs,
                                          start, decision_mask=mask)
                accounts[multiple, rules.name, name] = result
                tables.append({"cost_multiple": multiple, "policy": rules.name, "budget": name,
                               **_account_summary(result, mask[start:-1])})
    # Under default controls the new paths replicate, not silently replace, the existing account.
    comparison = base["results"]["HMM allocation"]["comparison"]
    if (accounts[1, "daily", "hmm"]["metrics"] != {k: v for k, v in comparison[0].items() if k != "strategy"}
            or accounts[1, "daily", "static"]["metrics"] != {
                k: v for k, v in comparison[1].items() if k != "strategy"}):
        raise ValueError("Daily experiment baseline disagrees with the existing regime engine")
    contrasts = []
    for multiple in COST_MULTIPLIERS:
        for rules in CONTROLS:
            a = accounts[multiple, rules.name, "hmm"]
            options = {"versus_static_same_control": accounts[multiple, rules.name, "static"]}
            if rules.name != "daily":
                options["versus_hmm_daily"] = accounts[multiple, "daily", "hmm"]
            for label, b in options.items():
                x = _paired_nav(a, b)
                contrasts.append({
                    "cost_multiple": multiple, "policy": rules.name, "comparison": label,
                    "status": "exploratory" if x is not None else "insolvent_or_nonfinite",
                    "intervals": [paired_bootstrap(x, block) for block in BLOCKS] if x is not None else [],
                })
    paths = (
        "regime_turnover.py", "regimes.py", "equity_account.py", "cointegration.py",
        "origins/regime/strategies/momentum.py", "origins/regime/strategies/mean_reversion.py",
        "origins/arbitrage/spread_builder.py", "origins/arbitrage/signals.py",
    )
    code_root = Path(__file__).resolve().parent
    return {
        "kind": PROTOCOL, "classification": "synthetic mechanics" if synthetic else "public historical proxy",
        "source": None if synthetic else SOURCE_URL, "source_sha256": source_sha256,
        "shares_assumed_in_proxy_units": True, "eligibility": "exploratory-only",
        "train_sessions": TRAINS, "refit_sessions": REFIT, "fit_iterations": FIT_ITERATIONS,
        "observations": len(prices), "first_date": dates[0], "first_decision_date": dates[start],
        "first_execution_eligible_date": dates[start + 1], "last_date": dates[-1],
        "fit_count": len(base["fits"]), "fit_converged": sum(r["converged"] for r in base["fits"]),
        "forecast": base["results"]["Next-session downside forecast"]["metrics"],
        "code_sha256": {p: sha256((code_root / p).read_bytes()).hexdigest() for p in paths},
        "python": platform.python_version(),
        "dependencies": {key: version(key) for key in ("numpy", "pandas", "scipy", "hmmlearn",
                                                        "scikit-learn", "statsmodels", "threadpoolctl")},
        "controls": [asdict(c) for c in CONTROLS], "cost_multiples": list(COST_MULTIPLIERS),
        "base_costs": {"commission_bps": config.commission_bps, "slippage_bps": config.slippage_bps,
                       "borrow_annual_rate": config.annual_borrow_rate},
        "bootstrap_seed": BOOTSTRAP_SEED, "primary_block_sessions": 20,
        "primary_comparison": {"policy": "combined", "cost_multiple": 1,
                               "against": "hmm daily", "outcome": "delta_sharpe"},
        "accounts": tables, "paired_contrasts": contrasts,
        "limitations": [
            "Total-return industry portfolios are revised research proxies, not tradable shares or the original equity dataset.",
            "Decide at known close; simulated fills at next observed close; model costs and short borrow are not quote or fill evidence.",
            "Zero multiplier removes commission and adverse slippage only; modeled borrow remains constant under every stress.",
            "Band threshold uses sleeve L1 target change; interval is between decisions, not guaranteed holding duration.",
            "Sharpe uses 252-session annualization and zero cash benchmark; risk and gross exposure are not matched across policies.",
            "Paired percentile circular-block intervals are conditional on fitted historical paths, not a t statistic or refitted sampling distribution.",
            "Intervals are not multiplicity-adjusted; all prespecified variants and sensitivity blocks are disclosed, no promotion decision.",
            "No raw returns, synthetic NAV paths, or per-date trade records are included in the report.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--french-zip", type=Path)
    source.add_argument("--synthetic", action="store_true")
    parser.add_argument("--sha256")
    args = parser.parse_args(argv)
    if bool(args.french_zip) != bool(args.sha256) or (args.sha256 and
            not re.fullmatch(r"[a-f0-9]{64}", args.sha256)):
        parser.error("An official local ZIP requires its verified SHA-256, never implied by filename.")
    try:
        frame = synthetic_panel() if args.synthetic else _parse_french(args.french_zip, args.sha256)
        possible = run(frame, synthetic=args.synthetic, source_sha256=args.sha256)
    except (ValueError, OSError, BadZipFile, csv.Error, np.linalg.LinAlgError) as exc:
        parser.error("Cannot verify or evaluate the local study: " + str(exc))
    print(json.dumps(possible, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
