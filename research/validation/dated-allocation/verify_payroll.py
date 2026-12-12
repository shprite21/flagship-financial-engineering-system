"""Recompute each BLS payroll change from the levels visible in its ALFRED vintage."""
import argparse
import csv
from datetime import date, timedelta
from hashlib import sha256
import io
import json
from pathlib import Path
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent


def verify(archive=None):
    receipt = json.loads((HERE / "alfred-receipt.json").read_bytes())
    releases = json.loads((HERE / "sources.json").read_bytes())["releases"]
    raw_csv = (HERE / "payroll-vintages.csv").read_bytes()
    if sha256(raw_csv).hexdigest() != receipt["csv_sha256"]:
        raise ValueError("ALFRED CSV digest differs from the capture receipt")
    if archive is not None:
        if sha256(archive.read_bytes()).hexdigest() != receipt["archive_sha256"]:
            raise ValueError("ALFRED ZIP digest differs from the capture receipt")
        with ZipFile(archive) as saved:
            if saved.read(receipt["csv_member"]) != raw_csv:
                raise ValueError("ALFRED ZIP and public vintage levels differ")
    vintage_days = [r["available_at"][:10] for r in releases]
    if vintage_days != receipt["vintages"]:
        raise ValueError("BLS and ALFRED release dates differ")
    fields = ["PAYEMS_" + day.replace("-", "") for day in vintage_days]
    table = csv.DictReader(io.StringIO(raw_csv.decode("utf-8-sig")))
    if table.fieldnames != ["observation_date", *fields]:
        raise ValueError("Unexpected series or vintage dates in the ALFRED CSV")
    levels = {row["observation_date"]:row for row in table}
    checked = 0
    for release, field in zip(releases, fields, strict=True):
        for month, expected in release["values"].items():
            current = date.fromisoformat(month + "-01")
            previous = (current - timedelta(days=1)).replace(day=1)
            change = int(levels[str(current)][field]) - int(levels[str(previous)][field])
            if change != expected:
                raise ValueError(f"{month} differs in {field}: BLS {expected}, ALFRED {change}")
            checked += 1
    return checked


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Verify the identity of the original local ZIP as well")
    print(f"Verified {verify(parser.parse_args().archive)} BLS estimates against ALFRED vintage levels.")
