"""Create or verify the synthetic personal-portfolio forecast experiment."""

import argparse
import csv
import hashlib
import io
import json
import platform
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1] / "apps" / "engine"
sys.path.insert(0, str(ENGINE))
from personal_portfolio.study import forecast_study


SEED = 735129
N_SESSIONS = 321
LOOKBACK = 60
ASSETS = ["Theme A ETF", "Theme B ETF", "Broad equity fund", "Bond fund", "Direct equity"]
UNDERLYINGS = ["Industry A", "Industry B", "Industry C", "Industry D", "Company E", "Bond index"]
DISCLOSURES = np.array([[.70, .30, 0, 0, 0, 0], [0, .35, .65, 0, 0, 0],
                        [.18, .12, .16, .29, .25, 0], [0, 0, 0, 0, 0, 1], [0, 0, 0, 0, 1, 0]])


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                       indent=2) + "\n").encode()


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def code_identities():
    files = {"study.py": ENGINE / "personal_portfolio" / "study.py", "reproduce.py": Path(__file__)}
    return {name: hash_bytes(p.read_bytes().replace(b"\r\n", b"\n")) for name, p in files.items()}


def fixture():
    start = date(2024, 1, 2)
    days = []
    while len(days) < N_SESSIONS:
        if start.weekday() < 5:
            days.append(start.isoformat())
        start += timedelta(days=1)
    rng = np.random.default_rng(SEED)
    market = rng.normal(0, .006, (N_SESSIONS-1, 1))
    theme = rng.normal(0, .012, (N_SESSIONS-1, 1))
    specific = rng.normal(0, 1, (N_SESSIONS-1, len(UNDERLYINGS)))
    # Fixed volatility break on a prespecified synthetic date.
    theme[155:220] *= 1.7
    underlying_returns = (market * np.array([1, .9, 1.1, .7, .8, .1])
                          + theme * np.array([1.2, 1, .95, .12, .05, 0])
                          + specific * np.array([.007, .006, .008, .005, .005, .002]))
    wrapper_returns = underlying_returns @ DISCLOSURES.T
    prices = np.vstack([np.ones(len(ASSETS)), np.cumprod(1 + wrapper_returns, axis=0)]) * 100
    prices = prices.round(8)
    marks, weights, quantities, cash_series = {}, {}, {}, {}
    units = np.array([120, 165, 335, 285, 75])
    # Precommitted whole-unit orders execute on their listed future session.
    schedule = {80: [30, -15, -25, 0, 0], 160: [-15, 20, 0, -10, 0],
                240: [20, -5, 0, -20, 5]}
    cash = 4000.0
    for i, d in enumerate(days):
        if i in schedule:
            change = np.array(schedule[i])
            units += change
            cash -= float(change @ prices[i])
        if cash < 0 or units.min() < 0:
            raise ValueError("Synthetic fixed-unit portfolio exceeded available cash or units")
        values = units * prices[i]
        nav = float(values.sum()) + cash
        marks[d] = dict(zip(ASSETS, prices[i].tolist()))
        weights[d] = dict(zip(ASSETS, (values/nav).tolist()))
        quantities[d] = dict(zip(ASSETS, units.tolist()))
        cash_series[d] = round(cash, 8)
    return dict(synthetic=True, seed=SEED, business_dates=days, marks=marks, weights=weights,
                quantities=quantities, cash_inr=cash_series, disclosures_as_of=days[0],
                disclosures={a: dict(zip(UNDERLYINGS, row.tolist())) for a, row in zip(ASSETS, DISCLOSURES)})


def thematic_example(inputs):
    days = inputs["business_dates"]
    d = days[-1]
    w = np.array([inputs["weights"][d][a] for a in ASSETS])
    panel = np.array([[inputs["marks"][day][a] for a in ASSETS] for day in days[-(LOOKBACK+1):]])
    cov = np.cov(panel[1:]/panel[:-1]-1, rowvar=False, ddof=1) * 252
    vol = np.sqrt(w @ cov @ w)
    component = w*(cov @ w)/vol
    themed = w[:2] @ DISCLOSURES[:2]
    other_funds = w[2:4] @ DISCLOSURES[2:4]
    overlap = np.minimum(themed, other_funds)
    return dict(as_of=d, first_mark=days[-(LOOKBACK+1)], sample_observations=LOOKBACK,
                annualization=252, annual_volatility=float(vol), investment_nav_weight=float(w.sum()),
                thematic_share_invested=float(w[:2].sum()/w.sum()), thematic_share_nav=float(w[:2].sum()),
                thematic_share_volatility=float(component[:2].sum()/vol),
                duplicated_share_thematic=float(overlap.sum()/themed.sum()),
                duplicated_share_nav=float(overlap.sum()), disclosures_as_of=inputs["disclosures_as_of"],
                contributions=dict(zip(ASSETS,component.tolist())),
                matched_underlying_nav_weight=dict(zip(UNDERLYINGS, overlap.tolist())))


def results(inputs, parameters):
    run = forecast_study(inputs["marks"], inputs["weights"], sessions=inputs["business_dates"], **parameters)
    summary = dict(synthetic=True, protocol=run["protocol"], summary=run["summary"],
                   exclusion_counts=run["exclusion_counts"], thematic_example=thematic_example(inputs))
    fields = ["decision", "outcome", "window_start", "sample_variance", "shrinkage_variance", "basket_return",
              "realized_squared_return", "sample_loss", "shrinkage_loss", *ASSETS]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for obs in run["observations"]:
        row = obs.copy()
        row.update(row.pop("frozen_weights"))
        writer.writerow(row)
    return {"results.json": json_bytes(summary), "paired-losses.csv": buffer.getvalue().encode()}


def create(destination):
    inputs = fixture()
    days = inputs["business_dates"]
    settings = dict(lookback=LOOKBACK, start=days[LOOKBACK+1], end=days[-1])
    files = {"synthetic-inputs.json": json_bytes(inputs), **results(inputs, settings)}
    manifest = dict(schema_version=1, synthetic=True, seed=SEED, parameters=settings,
                    created_utc=datetime.now(timezone.utc).isoformat(),
                    calendar="Synthetic weekdays with no holidays; every scheduled weekday has a close",
                    marks="Synthetic unadjusted closes; no dividends, taxes or fees in fixture",
                    sample="Close NAV weights from dated units and cash; next outcome always holds decision weights fixed",
                    code_sha256_lf=code_identities(), python=platform.python_version(), numpy=np.__version__,
                    sha256={name: hash_bytes(data) for name, data in files.items()})
    destination.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        (destination / name).write_bytes(data)
    (destination / "manifest.json").write_bytes(json_bytes(manifest))


def verify(path):
    manifest = json.loads(path.read_bytes())
    if (manifest["schema_version"] != 1 or manifest["synthetic"] is not True
            or manifest["code_sha256_lf"] != code_identities() or manifest["seed"] != SEED):
        raise ValueError("Use the synthetic study version and source identified by this manifest")
    if manifest["python"] != platform.python_version() or manifest["numpy"] != np.__version__:
        raise ValueError("Install the Python and NumPy versions recorded in the manifest")
    inputs = fixture()
    expected = {"synthetic-inputs.json": json_bytes(inputs), **results(inputs, manifest["parameters"])}
    for name, data in expected.items():
        recorded = manifest["sha256"][name]
        if hash_bytes(data) != recorded or hash_bytes((path.parent / name).read_bytes()) != recorded:
            raise ValueError(f"Reproduction mismatch for {name}")
    result = json.loads(expected["results.json"])
    print(f"Verified synthetic inputs and {result['summary']['observations']} paired forecasts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--create", type=Path, metavar="NEW_DIRECTORY")
    action.add_argument("--manifest", type=Path, default=HERE / "example" / "manifest.json")
    args = parser.parse_args()
    if args.create:
        create(args.create)
    else:
        verify(args.manifest)
