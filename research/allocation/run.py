"""Reproduce the allocation, coverage, curve and pricing measurements."""
import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1] / "apps" / "engine"
sys.path.insert(0, str(ENGINE))
from qresearch.allocation_study import AllocationConfig, allocation_study
from qresearch.coverage import CoverageConfig, coverage_study
from qresearch.option_methods import MethodsConfig, option_methods
from qresearch.term_structure import CurveConfig, curve_study


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def interval(returns, settings):
    idx = np.arange(settings["block"])
    rng = np.random.default_rng(settings["seed"])
    n = len(returns)
    def spread(x):
        scores = np.sqrt(252)*x.mean(axis=0)/x.std(axis=0, ddof=1)
        return float(scores[0]-scores[1])
    values = []
    for _ in range(settings["samples"]):
        starts = rng.integers(n, size=(n+len(idx)-1)//len(idx))
        sample = ((starts[:,None]+idx)%n).ravel()[:n]
        values.append(spread(returns[sample]))
    return dict(difference=spread(returns), percentile_95=np.quantile(values,[.025,.975]).tolist(), **settings)


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    spec = json.loads((HERE/"protocol.json").read_text())
    manifest = json.loads(args.manifest.read_text())
    if digest(args.prices) != spec["panel_sha256"] or manifest["processed_hashes"]["adj_close.csv"] != spec["panel_sha256"]:
        raise ValueError("Published study requires the identified original price panel and matching manifest")
    config = AllocationConfig(**spec["configuration"])
    assets = spec["universe"]
    frame = pd.read_csv(args.prices, usecols=["date", *assets])
    if not frame.date.is_monotonic_increasing or frame.date.duplicated().any():
        raise ValueError("Expected one ordered row per session")
    start = frame.index[frame.date.eq(spec["first_test"])].item() - config.training_returns - 1
    end = frame.index[frame.date.eq(spec["last_test"])].item()
    if start < 0:
        raise ValueError("Missing formation history")
    frame = frame.iloc[start:end+1].reset_index(drop=True)
    if not np.isfinite(frame[assets]).all().all() or frame[assets].min().min() <= 0:
        raise ValueError("Invalid price observations")
    history = dict(assets=assets, currency="USD", synthetic=False)
    args.output.mkdir(parents=True, exist_ok=True)
    with threadpool_limits(limits=1):
        clock = perf_counter()
        result = allocation_study(config, history, frame)["results"]
        seconds = perf_counter()-clock
        risk = coverage_study(CoverageConfig(window=config.training_returns),history,frame)["results"]
        pricing = option_methods(MethodsConfig(option_type="put",rate=.05))["results"]
        curve = curve_study(CurveConfig())["results"]
    wealth = pd.DataFrame(result["Comparison"]["wealth"]).set_index("date")
    wealth.to_csv(args.output/"wealth.csv",float_format="%.12f",lineterminator="\n")
    write_json(args.output/"decisions.json",result["Comparison"]["decisions"])
    pd.DataFrame(risk["Forecasts"]["observations"]).to_csv(args.output/"forecasts.csv",index=False,
                                                           float_format="%.12f",lineterminator="\n")
    compared = wealth[["regime_budget","pooled_budget"]].pct_change().dropna().to_numpy()
    summary = dict(assets=assets, first=wealth.index[1], last=wealth.index[-1], sessions=len(compared),
                   allocation={k:v["metrics"] for k,v in result.items() if k!="Comparison"},
                   inference=interval(compared,spec["bootstrap"]), risk={k:v for k,v in risk.items() if k!="Forecasts"},
                   illustrative_pricing=pricing, illustrative_curve=curve, allocation_seconds=seconds,
                   data=dict(panel_sha256=spec["panel_sha256"],manifest_sha256=digest(args.manifest),
                             provider=manifest["source"],retrieved_utc=manifest["retrieved_utc"],
                             point_in_time=manifest["source_is_point_in_time"]),
                   dependencies={k:version(k) for k in ("numpy","scipy","pandas","threadpoolctl","pydantic")},
                   input_sha256={str(p.relative_to(ENGINE.parents[1]).as_posix()):digest(p) for p in
                                 [HERE/"protocol.json",Path(__file__),*(ENGINE/"qresearch"/f for f in
                                  ("allocation_study.py","equity_account.py","coverage.py","risk_simulation.py",
                                   "term_structure.py","option_methods.py","options.py"))]},
                   artifact_sha256={p:digest(args.output/p) for p in ("wealth.csv","decisions.json","forecasts.csv")})
    write_json(args.output/"summary.json",summary)
    print(f"{len(compared)} sessions, {len(result['Comparison']['decisions'])} decisions, {seconds:.3f}s")
    print(summary["inference"])


if __name__ == "__main__":
    main()
