"""Adversarial checks on a disposable copy of a completed synthetic browser run."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from audit_monument_stream import audit, encode, key


def challenge(original):
    audit(original)
    with TemporaryDirectory(prefix="monument-check-") as temp:
        folder = Path(temp)
        source = original / "FLAGSHIP/evidence"
        data = folder / "FLAGSHIP/evidence"
        data.mkdir(parents=True)
        shutil.copytree(source / "chains", data / "chains")
        uri = (source / "registry.sqlite").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as src, closing(sqlite3.connect(data / "registry.sqlite")) as dst:
            src.backup(dst)
        recorded = (original / "checks.json").read_bytes()
        archive = (original / "capture-log.json").read_bytes()
        path = next(data.rglob("*.parquet"))
        partition = path.read_bytes()
        for case, error in (("control", None), ("frame", "Out-of-order frame"), ("ack", "Unconfirmed frames"),
                            ("prefix", "Reconnect report mismatch"), ("partition", "Changed quote partition"),
                            ("rehash", "Schedule head mismatch")):
            report = json.loads(recorded)
            evidence = json.loads(archive)
            if case == "frame":
                report["streams"][-1]["frames"][0]["sequence"] -= 1
            if case == "ack":
                report["streams"][-1]["acks"] -= 1
            if case == "prefix":
                report["results"][-1]["stream"]["resume"]["head"] = "0"*64
            if case == "rehash":
                evidence["body"]["changes"][5]["step"]["receipt"]["usable"] -= 1
                evidence["id"] = report["results"][-1]["proof"]["id"] = key(evidence["body"])
            path.write_bytes(partition[:-1] + bytes([partition[-1] ^ 1]) if case == "partition" else partition)
            (folder / "capture-log.json").write_bytes(encode(evidence))
            (folder / "checks.json").write_bytes(encode(report))
            try:
                audit(folder)
            except ValueError as exc:
                if str(exc) != error:
                    raise
                print(case, "rejected", str(exc))
            else:
                if error:
                    raise AssertionError("Alteration accepted in " + case)
                print(case, "verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    challenge(parser.parse_args().folder)
