"""Controlled changes to the four historical research stages on a fixed synthetic panel."""
import json
import shutil
import subprocess
import sys
from hashlib import sha256
from zipfile import ZipFile
import pandas as pd
import pytest

from evidence.storage import digest
from research.workspace import ResearchRequest, pipeline_for, run_research
from scripts.single_strategy_example import example_spec
from research.component_sources import component_sources, verify_component_archive


def test_isolated_signal_implementation_changes_actual_targets(tmp_path):
    """Run a local working-copy variant in a fresh interpreter, never execute imported trial archives."""
    from research.workspace import PROJECT_ROOT, research_source_hash
    files = {}
    installed = research_source_hash(files=files)
    root = tmp_path/'engine'
    for name in files:
        target = root/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT_ROOT/name, target)
    probe = """
import json
from research.workspace import ResearchRequest, pipeline_for, make_demo_bundle, research_source_hash
from research.component_sources import component_sources
from evidence.storage import digest
from pathlib import Path
from strategies.momentum import core
assert Path(core.__file__).resolve().is_relative_to(Path.cwd())
files = {}
source = research_source_hash(files=files)
versions = component_sources(files)
request = ResearchRequest.model_validate_json(Path('request.json').read_text())
bundle = make_demo_bundle()
result = pipeline_for(request).run(bundle)
print(json.dumps(dict(source=source, stages={s:v['sha256'] for s,v in versions['stages'].items()},
                      inputs=digest(bundle.close().to_csv()), targets=digest(result.weights.to_csv()),
                      returns=digest(result.backtest.returns.to_csv()))))
"""
    (root/'request.json').write_text(example_spec().research.model_dump_json())
    def run():
        return json.loads(subprocess.check_output([sys.executable, '-B', '-c', probe], cwd=root, timeout=60))
    baseline = run()
    assert baseline['source'] == installed
    path = root/'strategies/momentum/core.py'
    old = b'raw = np.sign(scores).where(scores.notna(), 0.0)'
    content = path.read_bytes()
    assert content.count(old) == 1
    path.write_bytes(content.replace(old, old.replace(b'sign(scores)', b'sign(-scores)')))
    variant = run()
    assert variant['inputs'] == baseline['inputs']
    assert variant['source'] != installed
    assert [s for s,v in baseline['stages'].items() if v != variant['stages'][s]] == ['signal']
    assert variant['targets'] != baseline['targets'] and variant['returns'] != baseline['returns']


def test_source_edit_attribution_and_archive_integrity(tmp_path, monkeypatch):
    from research import workspace
    original = workspace.code_provenance(tmp_path, catalogue=True)
    raw = (tmp_path/'source.zip').read_bytes()
    verify_component_archive(raw, original)
    root = tmp_path/'isolated'
    with ZipFile(tmp_path/'source.zip') as archive:
        archive.extractall(root)
        files = {name: sha256(archive.read(name)).hexdigest() for name in archive.namelist()}
    expected = original['component_sources']
    assert component_sources(files) == expected
    monkeypatch.setattr(workspace, 'PROJECT_ROOT', root)
    assert workspace.research_source_hash() == original['source_sha256']
    for path, affected in {
        'strategies/momentum/core.py': {'signal'},
        'portfolio/weighting.py': {'sizing'},
        'risk/management.py': {'risk'},
        'risk/costs.py': {'execution'},
        'backtesting/engine.py': {'execution'},
        'strategies/utils.py': {'signal', 'sizing'},
        'risk/__init__.py': {'risk', 'execution'},
        'data/models.py': set(expected['stages']),
        'paper/accounting.py': set(),
    }.items():
        target = root/path
        initial = target.read_bytes()
        target.write_bytes(initial + b'\n# isolated source edit\n')
        modified = {}
        assert workspace.research_source_hash(files=modified) != original['source_sha256']
        actual = component_sources(modified)
        assert {s for s, v in actual['stages'].items() if
                v['sha256'] != expected['stages'][s]['sha256']} == affected
        assert (actual['other_sha256'] != expected['other_sha256']) == (not affected)
        with pytest.raises(ValueError, match='differ'):
            verify_component_archive(raw, {**original, 'component_sources': actual})
        target.write_bytes(initial)
    with pytest.raises(ValueError, match='Incomplete'):
        component_sources({k:v for k,v in files.items() if k != 'risk/costs.py'})
    with pytest.raises(ValueError, match='Unreadable'):
        verify_component_archive(b'broken', original)
    verify_component_archive(b'legacy', {'source_sha256':'a'*64})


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
        assert provenance['component_sources'] == base['provenance']['component_sources']
        verify_component_archive((folder/'source.zip').read_bytes(), provenance)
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
