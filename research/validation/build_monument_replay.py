"""Build and exercise a private, source-only replay bundle with no account or provider inputs."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from setuptools.build_meta import build_wheel

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "apps/engine"
# Explicit allowlist. No browser files, credentials, profile databases, native binaries or raw reports.
FILES = {
    "data": ("__init__.py", "features.py", "ingestion.py", "models.py", "validation.py",
             "index_members.py", "synthetic_breadth.py", "correlation_panel.py", "variance_sessions.py", "direction_panel.py",
             "activity_path.py",
             "index_chain.py", "synthetic_chain.py", "chain_partitions.py", "nse_fo.py", "nse_identities.py"),
    "evidence": ("__init__.py", "storage.py"),
    "monument": ("__init__.py", "chain.py", "snapshots.py", "restore.py", "coverage.py", "receipts.py",
                 "nifty-reports-v1.json", "nifty-receipts-v1.json", "intraday.py", "tape.py",
                 "smile.py", "surface.py", "forecast.py", "forecasts.py", "attribution.py",
                 "breadth.py", "participation.py", "correlation.py", "dependence.py", "implied_dependence.py",
                 "variance.py", "session_variance.py", "variance_scores.py", "variance-protocol-v1.json",
                 "direction.py", "direction_model.py", "direction_scores.py", "direction-protocol-v1.json",
                 "momentum.py", "replay_flow.py", "price_momentum.py", "decisions.py", "decision_pair.py"),
    "qresearch": ("__init__.py", "options.py", "index_options.py", "econometrics.py", "modeling.py",
                  "research_validation.py", "coverage.py", "risk_simulation.py"),
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def hashed(raw):
    return sha256(raw).hexdigest()


def build(base):
    # Setuptools writes build metadata. Give it a fresh source copy for every run.
    source = base / "source"
    paths = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others",
                                     "--exclude-standard", "--", "apps/engine"], cwd=ROOT).decode().split("\0")
    for name in filter(None, paths):
        src = (ROOT / name).resolve(strict=True)
        if src.suffix.lower() not in {".py", ".toml", ".txt", ".md", ".hpp", ".cu", ".cpp", ".json"}:
            continue
        target = source / src.relative_to(ENGINE)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(src.read_bytes())
    previous = Path.cwd()
    try:
        os.chdir(source)
        name = build_wheel(str(base))
    finally:
        os.chdir(previous)
    with ZipFile(base / name) as wheel:
        files = {}
        for folder, members in FILES.items():
            for member in members:
                rel = f"{folder}/{member}"
                files[rel] = wheel.read(rel)
                check(files[rel] == (ENGINE / rel).read_bytes(), f"Wheel differs for {rel}")
    # The replay engine hashes this file beside the packages. Keep it private to the
    # extracted bundle instead of installing a generic lock file into site-packages.
    lock = "requirements.lock.txt"
    files[lock] = (source / lock).read_bytes()
    check(files[lock] == (ENGINE / lock).read_bytes(), "Lock changed during packaging")
    pinned = {key: hashed(raw) for key, raw in files.items()}
    files["manifest.json"] = json.dumps(pinned, sort_keys=True, separators=(",", ":")).encode()
    package = base / "monument-replay.zip"
    with ZipFile(package, "x") as archive:
        for key, raw in sorted(files.items()):
            entry = ZipInfo(key)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, raw)
    return package, pinned


def verify(base, package, pinned, snapshot, reports, tape=None, surface=None, forecasts=None, review=None,
           attribution=None, breadth=None, correlation=None, variance=None, direction=None, momentum=None,
           decision=None, decision_review=None):
    runtime = base / "runtime"
    with ZipFile(package) as bundle:
        check(json.loads(bundle.read("manifest.json")) == pinned, "Manifest mismatch")
        check(sorted(bundle.namelist()) == sorted([*pinned, "manifest.json"]), "Unexpected file")
        for path, expected in pinned.items():
            raw = bundle.read(path)
            check(hashed(raw) == expected, "Hash mismatch")
            target = runtime / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)

    def isolated(module, *args, negative=False):
        code = ("import runpy,sys;sys.path.insert(0,sys.argv.pop(1));"
                "runpy.run_module(sys.argv.pop(1),run_name='__main__')")
        run = subprocess.run([sys.executable, "-I", "-B", "-c", code, runtime, module, *args],
                             cwd=runtime, capture_output=True, timeout=60)
        if negative:
            check(run.returncode != 0 and b"requirements.lock.txt" in run.stderr,
                  "Missing lock failed to stop replay")
            return
        check(run.returncode == 0, f"Isolated {module} returned {run.returncode}")
        result = json.loads(run.stdout)
        check(result["execution"] == "disabled", "Execution enabled")
        return result

    lock = runtime / "requirements.lock.txt"
    lock.rename(runtime / "omitted.lock")
    isolated("monument.snapshots", snapshot, negative=True)
    (runtime / "omitted.lock").rename(lock)
    result = isolated("monument.snapshots", snapshot)
    restored = isolated("monument.restore", snapshot, "--root", base / "fresh")
    archive = isolated("monument.receipts", reports)
    check(result["verified"] and restored["restored"] and result["id"] == restored["id"], "ID mismatch")
    check(archive["verified"], "Report mismatch")
    proof = dict(snapshot=result, restored=restored, reports=archive, missing_lock_rejected=True)
    if tape is not None:
        chart = isolated("monument.tape", tape)
        check(chart["verified"] and chart["anchor"] == result["id"] and
              chart["classification"] == "synthetic-model" and chart["samples"] == 240 and
              chart["minutes"] == 60, "Chart does not belong to this snapshot")
        proof["tape"] = chart
    if surface is not None:
        study = isolated("monument.surface", surface)
        check(study["verified"] and study["anchor"] == result["id"] and
              study["classification"] == "synthetic-fit" and study["nodes"] == 84 and
              study["slices"] == 9, "Surface does not belong to this snapshot")
        proof["surface"] = study
    if forecasts or review:
        check(tape and forecasts and review, "Supply matching tape, forecasts and review")
        first = isolated("monument.forecasts", forecasts)
        second = isolated("monument.forecasts", review)
        check(first["verified"] and second["verified"] and first["advance"] is None and
              second["advance"] is not None and first["id"] == second["book"] and
              first["tape"] == second["tape"] == proof["tape"]["id"], "Forecast evidence mismatch")
        proof.update(forecasts=first, review=second)
    if attribution:
        check(forecasts is not None, "Supply the original forecasts for attribution")
        result = isolated("monument.attribution", attribution, forecasts)
        check(result["book"] == proof["forecasts"]["id"] and result["signal"] == "NO SIGNAL",
              "Attribution mismatch")
        proof["attribution"] = result
    if breadth:
        paired = isolated("monument.participation", breadth)
        check(paired["verified"] and paired["anchor"] == proof["snapshot"]["id"] and paired["signal"] == "NO SIGNAL",
              "Breadth does not belong to this snapshot")
        proof["breadth"] = paired
    if correlation:
        study = isolated("monument.correlation", correlation)
        check(study["verified"] and study["anchor"] == proof["snapshot"]["id"] and
              study["execution"] == "disabled" and study["signal"] == "NO SIGNAL",
              "Correlation study does not belong to this snapshot")
        proof["correlation"] = study
    if variance:
        study = isolated("monument.variance", variance)
        check(study["verified"] and study["issues"] == 160 and study["signal"] == "NO SIGNAL",
              "Inconsistent independent variance experiment")
        proof["variance"] = study
    if direction:
        study = isolated("monument.direction", direction)
        check(study["verified"] and study["issues"] == 160 and study["signal"] == "NO SIGNAL",
              "Invalid direction study")
        proof["direction"] = study
    if momentum:
        check(tape is not None, "Supply the original tape with momentum evidence")
        study = isolated("monument.momentum", momentum, tape)
        check(study["verified"] and study["signal"] == "NO SIGNAL" and study["tape"] == proof["tape"]["id"],
              "Momentum does not match the tape")
        proof["momentum"] = study
    if decision or decision_review:
        check(decision and tape, "Supply the decision issue and tape together")
        args = ["--review", decision_review] if decision_review else []
        study = isolated("monument.decision_pair", decision, tape, *args)
        check(study["verified"] and study["signal"] == "NO SIGNAL" and study["tape"] == proof["tape"]["id"]
              and bool(study["review"]) == bool(decision_review), "Decision replay mismatch")
        proof["decision"] = study
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--tape", type=Path, help="Optional simulation exported for this snapshot")
    parser.add_argument("--surface", type=Path, help="Optional volatility study exported for this snapshot")
    parser.add_argument("--forecasts", type=Path, help="Frozen forecast book for the supplied tape")
    parser.add_argument("--review", type=Path, help="Outcome review for the supplied book")
    parser.add_argument("--attribution", type=Path, help="Signal breakdown linked to the frozen book")
    parser.add_argument("--breadth", type=Path, help="Paired synthetic breadth for this snapshot")
    parser.add_argument("--correlation", type=Path, help="Synthetic correlation study for this snapshot")
    parser.add_argument("--momentum", type=Path, help="Closed momentum prefix for the supplied tape")
    parser.add_argument("--direction", type=Path, help="Independent synthetic nested direction study")
    parser.add_argument("--variance", type=Path, help="Independent synthetic walk-forward study")
    parser.add_argument("--decision", type=Path, help="Frozen synthetic issue for the supplied tape")
    parser.add_argument("--decision-review", type=Path, help="Quote review for that frozen issue")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="monument-replay-") as tmp:
        base = Path(tmp)
        package, pinned = build(base)
        proof = verify(base, package, pinned, args.snapshot.resolve(strict=True), args.reports.resolve(strict=True),
                       args.tape.resolve(strict=True) if args.tape else None,
                       args.surface.resolve(strict=True) if args.surface else None,
                       args.forecasts.resolve(strict=True) if args.forecasts else None,
                       args.review.resolve(strict=True) if args.review else None,
                       args.attribution.resolve(strict=True) if args.attribution else None,
                       args.breadth.resolve(strict=True) if args.breadth else None,
                       args.correlation.resolve(strict=True) if args.correlation else None,
                       args.variance.resolve(strict=True) if args.variance else None,
                       args.direction.resolve(strict=True) if args.direction else None,
                       args.momentum.resolve(strict=True) if args.momentum else None,
                       args.decision.resolve(strict=True) if args.decision else None,
                       args.decision_review.resolve(strict=True) if args.decision_review else None)
        raw = package.read_bytes()
        with args.out.open("xb") as output:
            output.write(raw)
        print(json.dumps(dict(sha256=hashed(raw), files=len(pinned), **proof), sort_keys=True))


if __name__ == "__main__":
    main()
