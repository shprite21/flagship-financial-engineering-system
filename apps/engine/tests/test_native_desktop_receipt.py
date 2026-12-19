"""Artificial receipt fixtures exercise the reader, not WebView2."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import zlib

import pytest

READER = Path(__file__).resolve().parents[3] / "research/validation/verify_desktop_native_receipt.py"
RUN = "8" * 32
BUILD = "demo-build-1"
PROFILE = "monument-preview-AB12cd"


def write(p, document):
    p.write_text(json.dumps(document), encoding="utf-8")


def png(color):
    def chunk(key, data):
        return struct.pack(">I", len(data)) + key + data + struct.pack(">I", zlib.crc32(key + data))

    pixels = (b"\0" + color * 128) * 96
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 128, 96, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


@pytest.fixture
def receipts(tmp_path):
    run, profile = tmp_path / ("desktop-run-" + RUN), tmp_path / PROFILE
    run.mkdir()
    profile.mkdir()
    write(run / "result.json", dict(mode="synthetic", execution="disabled", build=BUILD, runtime="146.0.1.2",
        result="verified", stage="shutdown", firstPaintMs=30, elapsedMs=62, profile=PROFILE, enginePid=54,
        peakBytes=10_000))
    write(profile / "desktop-ready.json", dict(protocol=1, build=BUILD, pid=80, profile=PROFILE, mode="synthetic",
        execution="disabled", port=3001, callback=3002, enginePort=3003, enginePid=54, readyMs=18))
    write(profile / "desktop-closed.json", dict(protocol=1, build=BUILD, pid=80, outcome="owner-stopped",
        durationMs=55, drainMs=9, nodePeakKiB=11000, cpuMicroseconds={"user": 17, "system": 2}))
    (run / "monument.png").write_bytes(png(b"\0\0\0"))
    (run / "fes.png").write_bytes(png(b"\xff\xff\xff"))
    return tmp_path, run, profile


def invoke(root, exit_code=0):
    return subprocess.run([sys.executable, "-B", str(READER), str(root), "--id", RUN, "--build", BUILD,
                           "--exit-code", str(exit_code)], capture_output=True)


def test_cli_reads_receipt_without_claiming_launch_or_trust(receipts):
    out = invoke(receipts[0])
    assert out.returncode == 0, out.stderr
    payload = json.loads(out.stdout)
    assert payload["classification"] == "local-native-receipt-consistency"
    assert payload["execution"] == "disabled"
    assert payload["transport_only"] and not payload["trust_verified_by_reader"]
    assert not payload["interactive_install_verified"]
    assert payload["frames"]["fes"]["dimensions"] == [128, 96]
    assert invoke(receipts[0], 1).returncode == 2


@pytest.mark.parametrize(("source", "field", "value"), [
    ("native", "profile", "../unrelated"),
    ("native", "stage", "local service startup"),
    ("native", "execution", "enabled"),
    ("native", "elapsedMs", 0),
    ("native", "runtime", "146.0.1.2 beta"),
    ("ready", "build", "modified-build"),
    ("ready", "enginePid", 11),
    ("ready", "enginePort", 3001),
    ("close", "pid", 1234),
    ("close", "outcome", "engine-lost"),
])
def test_linked_evidence_fails_closed(receipts, source, field, value):
    root, run, profile = receipts
    paths = {"native": run / "result.json", "ready": profile / "desktop-ready.json",
             "close": profile / "desktop-closed.json"}
    path = paths[source]
    data = json.loads(path.read_bytes())
    data[field] = value
    write(path, data)
    assert invoke(root).returncode == 2


def test_crop_duplicate_or_missing_capture_cannot_pass(receipts):
    root, run, _ = receipts
    original = (run / "monument.png").read_bytes()
    path = run / "fes.png"
    expected = path.read_bytes()
    for corrupted in (original, expected[:-7], expected[:100] + b"x" + expected[101:]):
        path.write_bytes(corrupted)
        assert invoke(root).returncode == 2
    path.unlink()
    assert invoke(root).returncode == 2
