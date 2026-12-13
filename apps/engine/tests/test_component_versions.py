"""Controlled changes to the four historical research stages on a fixed synthetic panel."""
import json
import pandas as pd

from evidence.storage import digest
from research.workspace import ResearchRequest, pipeline_for, run_research
from scripts.single_strategy_example import example_spec


def test_independent_versions_and_outputs(tmp_path):
    original = example_spec().research.model_dump()
    changes = {
        "signal": {"sleeves": [{**original["sleeves"][0], "lookback": 42}]},
        "sizing": {"portfolio_method": "equal"},
        "risk": {"volatility_target": .04},
        "execution": {"commission_bps": 20},
    }
    base = run_research(ResearchRequest.model_validate(original), tmp_path/"base")
    stages = base["provenance"]["components"]
    assert set(stages) == set(changes)
    for name, delta in changes.items():
        request = ResearchRequest.model_validate({**original, **delta})
        folder = tmp_path/name
        run_research(request, folder)
        trial = json.loads((folder/"result.json").read_bytes())
        assert trial["data"]["snapshot_sha256"] == base["data"]["snapshot_sha256"]
        assert trial["data"]["evaluation_start"] == base["data"]["evaluation_start"]
        provenance = trial["provenance"]
        source = provenance["source_sha256"]
        assert source == base["provenance"]["source_sha256"]
        versions = provenance["components"]
        assert [k for k in stages if versions[k]["sha256"] != stages[k]["sha256"]] == [name]
        replay = pipeline_for(ResearchRequest.model_validate(trial["request"])).component_versions(source)
        for key, version in versions.items():
            assert version["sha256"] == replay[key]["sha256"] == digest(dict(
                schema=1, stage=key, source_sha256=source, settings=version["settings"]))
        assert ((folder/"targets.csv").read_bytes() == (tmp_path/"base/targets.csv").read_bytes()) == (name == "execution")
        assert trial["metrics"]["total_return"] != base["metrics"]["total_return"]
        if name == "execution":
            def weights(path):
                return pd.read_csv(path, index_col=0, parse_dates=True, float_precision="round_trip")
            held = weights(folder/"executed_weights.csv")
            reference = weights(tmp_path/"base/executed_weights.csv")
            targets = weights(folder/"targets.csv").loc[:,held.columns]
            # Weekly targets become holdings on the next observed session. Between
            # rebalances costs change NAV, so even identical targets can drift apart.
            weeks = held.index.to_period("W-FRI")
            resets = held.index[1:][weeks[1:] != weeks[:-1]]
            pd.testing.assert_frame_equal(held.loc[resets], targets.shift(1).loc[resets], check_exact=True)
            pd.testing.assert_frame_equal(held.loc[resets], reference.loc[resets], check_exact=True)
            assert not held.equals(reference)
            assert trial["metrics"]["total_return"] < base["metrics"]["total_return"]


def test_shared_limit_and_code_changes_cannot_appear_isolated():
    data = example_spec().research.model_dump()
    def versions(source, **overrides):
        return pipeline_for(ResearchRequest.model_validate({**data, **overrides})).component_versions(source)
    base = versions("a"*64)
    capped = versions("a"*64, max_asset_weight=.1)
    assert {k for k in base if base[k] != capped[k]} == {"sizing","risk"}
    upgraded = versions("b"*64)
    assert all(v["sha256"] != upgraded[k]["sha256"] for k,v in base.items())
