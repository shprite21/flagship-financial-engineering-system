"""Capture, backfill, inspect and verify the offline Monument feed."""
import argparse
import json
import os
from pathlib import Path

from data.chain_partitions import audit, manifest_for
from data.synthetic_chain import EXPIRIES, STEPS, SyntheticChain
from evidence.storage import Store, canonical
from monument.snapshots import KIND, package, publish, replay


def backfill(store, cycles, scenarios, destination=None):
    """Idempotent by snapshot ID. A failed publication is safe to repeat."""
    for scenario in scenarios:
        for cycle in cycles:
            snapshot = publish(store, SyntheticChain(), cycle, scenario)
            manifest = manifest_for(store, snapshot.id)
            if destination:
                destination.mkdir(parents=True, exist_ok=True)
                path = destination / f"{snapshot.id}.json"
                raw = canonical(package(store, snapshot.id).model_dump(mode="json")).encode()
                replay(raw)
                try:
                    with path.open("xb") as output:
                        output.write(raw)
                except FileExistsError:
                    if path.read_bytes() != raw:
                        raise ValueError("Existing export differs. Use a fresh directory.") from None
            yield dict(id=snapshot.id, cycle=cycle, scenario=scenario,
                       usable=snapshot.chain.usable, expected=snapshot.chain.expected,
                       watermark=snapshot.chain.watermark, parquet_sha256=manifest["sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("Q_FLAGSHIP_DATA"))
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--synthetic", action="store_true")
    actions.add_argument("--audit", action="store_true")
    parser.add_argument("--cycle", choices=(*EXPIRIES, "all"), default="all")
    parser.add_argument("--scenario", choices=(*STEPS, "all"), default="all")
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.root is None:
        parser.error("Specify the research profile with --root or Q_FLAGSHIP_DATA")
    if args.audit and not (args.root / "evidence" / "registry.sqlite").is_file():
        parser.error("No existing evidence registry")
    store = Store(args.root / "evidence")
    if args.synthetic:
        cycles = tuple(EXPIRIES) if args.cycle == "all" else (args.cycle,)
        scenarios = STEPS if args.scenario == "all" else (args.scenario,)
        for item in backfill(store, cycles, scenarios, args.export):
            print(json.dumps(item))
    report = audit(store, KIND)
    print(json.dumps(report))
    if report["incomplete"] or report["orphans"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
