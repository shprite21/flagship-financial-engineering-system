"""CLI verification reads the registry and must reject plausible but unrelated records."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "apps/engine"))
from evidence.storage import Store


def test_replay_is_bound_to_stored_source_input_and_result(tmp_path):
    output = tmp_path / "evidence"
    original, verified = tmp_path / "record.json", tmp_path / "verify.json"

    def launch(*args, ok=True):
        command = [sys.executable, str(HERE / "run.py"), "--root", str(output), *map(str, args)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        if ok:
            assert result.returncode == 0, result.stderr
            return json.loads(result.stdout)["run_id"]
        assert result.returncode != 0 and "Synthetic control mismatch" in result.stderr

    key = launch("--synthetic", "--export", original)
    assert key == launch("--verify", key, "--export", verified)
    assert original.read_bytes() == verified.read_bytes()
    assert json.loads(verified.read_bytes())["run_id"] == key
    store = Store(output)
    run = store.get(key, "persistence_run")
    for field, kind in (("archive", "persistence_sources"), ("recording", "persistence_fixture")):
        other = store.get(run[field], kind)
        if field == "archive":
            other["engine_zip"] = "dW50cnVzdGVk"
        else:
            other["bars"][1700]["close"] += .01
        variant = store.put("persistence_run", {**run, field: store.put(kind, other)})
        launch("--verify", variant, ok=False)
    changed = store.get(key, "persistence_run")
    changed["results"]["ordinary"]["simulated_book"]["account"]["fills"][0]["quantity"] += 1
    launch("--verify", store.put("persistence_run", changed), ok=False)
    assert store.get(key, "persistence_run") == run
    assert not store.events(key)
