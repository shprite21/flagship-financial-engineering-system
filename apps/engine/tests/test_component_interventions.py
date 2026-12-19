"""Registered source interventions on the local seed-7 panel, never on uploaded code."""
import json
import math
import shutil
import statistics
import subprocess
import sys

import numpy as np

from research.workspace import PROJECT_ROOT, research_source_hash
from scripts.single_strategy_example import example_spec

PROBE = """
import json
from pathlib import Path
from research.workspace import ResearchRequest, make_demo_bundle, pipeline_for, research_source_hash
from research.component_sources import component_sources
from portfolio import weighting
from risk import costs, management
for mod in (weighting, costs, management):
    assert Path(mod.__file__).resolve().is_relative_to(Path.cwd())
files = {}
source = research_source_hash(files=files)
request = ResearchRequest.model_validate_json(Path('request.json').read_text())
bundle = make_demo_bundle()
result = pipeline_for(request).run(bundle)
bt = result.backtest
print(json.dumps(dict(
    source=source, versions=component_sources(files),
    prices=bundle.close().values.tolist(),
    signals=result.signals['mean_reversion'].weights.values.tolist(),
    targets=result.weights[bundle.close().columns].values.tolist(),
    held=bt.weights[bundle.close().columns].values.tolist(),
    gross=bt.gross_returns.tolist(), net=bt.returns.tolist(),
    costs=bt.costs.tolist(), turnover=bt.turnover.tolist(),
), allow_nan=False))
"""


def normalize(values):
    total = sum(values)
    return [v / total if total else 0 for v in values]


def scalar_reference(prices, variant):
    """Independent daily fractional account with a prior-close signal and one-row lag."""
    zeros = [0.] * len(prices[0])
    changes = [zeros] + [[x / y - 1 for x, y in zip(today, yesterday)]
                         for today, yesterday in zip(prices[1:], prices)]
    raw, target, drift = zeros, zeros, zeros
    series = []
    out = {k: [] for k in ("signals", "targets", "held", "gross", "net", "costs", "turnover")}
    for t, row in enumerate(changes):
        turnover = sum(abs(w - old) for w, old in zip(target, drift))
        fee = turnover * (20 if variant == "execution" else 2) / 10000
        gross = sum(w * r for w, r in zip(target, row))
        net = gross - fee - turnover * 3 / 10000
        drift = [w * (1 + r) / (1 + net) for w, r in zip(target, row)]
        for key, value in zip(("held", "gross", "net", "costs", "turnover"),
                              (target, gross, net, fee, turnover)):
            out[key].append(value)
        active = zeros
        if t >= 22:
            active = [float(col[-1] <= statistics.mean(col) - 1.5 * statistics.stdev(col))
                      for col in zip(*changes[t-21:t])]
        out["signals"].append(normalize(active))
        scores = active
        if variant == "sizing":
            inverse = [1 / statistics.stdev(col) for col in zip(*changes[t-62:t+1])] if t >= 62 else zeros
            scores = [min(x, .6) * flag for x, flag in zip(normalize(inverse), active)]
        scale_vol = statistics.stdev(series[-21:]) * math.sqrt(252) if t >= 21 else 0
        scale = min(.10 / scale_vol, 2.) if scale_vol else 1.
        series.append(sum(w * r for w, r in zip(raw, row)))
        cap = .3 if variant == "risk" else .6
        raw = [min(w, cap) for w in normalize(scores)]
        scaled = [min(w * scale, cap) for w in raw]
        target = [w / max(1, sum(scaled)) for w in scaled]
        out["targets"].append(target)
    return out


def test_registered_implementation_interventions(tmp_path):
    files = {}
    installed = research_source_hash(files=files)
    for name in files:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT_ROOT / name, tmp_path / name)
    request = example_spec().research.model_copy(update={
        "sleeves": [example_spec().research.sleeves[0].model_copy(
            update={"strategy": "mean_reversion", "lookback": 21})],
        "portfolio_method": "equal", "rebalance": "daily", "max_asset_weight": .6,
    })
    (tmp_path / "request.json").write_text(request.model_dump_json())

    def run(variant):
        result = json.loads(subprocess.check_output(
            [sys.executable, "-B", "-c", PROBE], cwd=tmp_path, timeout=60))
        for name, expected in scalar_reference(result["prices"], variant).items():
            np.testing.assert_allclose(result[name], expected, rtol=0, atol=1e-10,
                                       err_msg=f"{variant}/{name}")
        return result

    base = run("baseline")
    assert base["source"] == installed
    interventions = {
        "sizing": ("portfolio/weighting.py", b"if method == 'equal':", b"if False:",
                   b"if method == 'inverse_volatility':", b"if method == 'equal':"),
        "risk": ("risk/management.py", b"upper=self.config.max_asset_weight,",
                 b"upper=self.config.max_asset_weight / 2,"),
        "execution": ("risk/costs.py", b"return turnover_series.abs() * (self.cost_bps /",
                      b"return turnover_series.abs() * (10 * self.cost_bps /"),
    }
    for stage, (name, *edits) in interventions.items():
        path = tmp_path / name
        original = modified = path.read_bytes()
        for old, new in zip(edits[::2], edits[1::2]):
            assert modified.count(old) == 1
            modified = modified.replace(old, new)
        path.write_bytes(modified)
        trial = run(stage)
        path.write_bytes(original)
        assert trial["prices"] == base["prices"] and trial["signals"] == base["signals"]
        assert trial["source"] != installed
        assert trial["versions"]["other_sha256"] == base["versions"]["other_sha256"]
        assert [key for key, version in trial["versions"]["stages"].items()
                if version != base["versions"]["stages"][key]] == [stage]
        assert (base["targets"] == trial["targets"]) == (stage == "execution")
        assert trial["net"] != base["net"]
        if stage == "execution":
            assert base["gross"] == trial["gross"] and trial["costs"] != base["costs"]
        if stage == "risk":
            assert max(map(max, trial["targets"])) == .3 < max(map(max, base["targets"]))
