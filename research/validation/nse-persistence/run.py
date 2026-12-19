"""Record or verify only the registered artificial study. Never import an archived engine or supplied code."""
import argparse
import base64
import io
import json
import math
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "apps/engine"))

from control import check, require
from fixture import tape
from evidence.storage import Store, canonical, digest
from paper.persistence import replay_daily
from research.component_sources import component_sources, verify_component_archive
from research.persistence import PROTOCOL, ROSTER, registered_pipeline
from research.workspace import research_source_hash
from strategies.momentum.persistence import PersistentBlocks

# Fixed clock transitions, split, bonus, ex date, payment, end. One-based for the reader.
STEPS = (147, 148, 169, 170, 171, 178, 179, 188, 189, 192, 195, 235)


def sources():
    protocol = (HERE / "protocol.json").read_bytes()
    formation = (HERE.parent / "nse-momentum/protocol.json").read_bytes()
    rule = json.loads(protocol)
    require(digest(protocol) == PROTOCOL and rule["id"] == PersistentBlocks.NAME, "protocol")
    require(digest(formation) == rule["formation_protocol_sha256"] and
            list(json.loads(formation)["selection_isins_as_of_formation"]) == rule["symbols"] == list(ROSTER),
            "formation")
    files = {}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        class Snapshot:
            def writestr(self, name, content):
                archive.writestr(zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED)
        engine = research_source_hash(Snapshot(), files=files)
    provenance = dict(source_sha256=engine, component_sources=component_sources(files))
    verify_component_archive(buffer.getvalue(), provenance)
    extra = {name: (HERE / name).read_bytes() for name in ("fixture.py", "control.py", "run.py")}
    extra.update(protocol=protocol, formation=formation)
    return dict(**provenance, study={name: digest(data) for name, data in extra.items()},
                inputs={name: base64.b64encode(data).decode() for name, data in extra.items()},
                engine_zip=base64.b64encode(buffer.getvalue()).decode())


def number(x):
    return None if math.isnan(x) else float(x)


def excerpt(result, ledger, proof, feed):
    signal = result.signals[PersistentBlocks.NAME]
    account = ledger["account"]
    rows = []
    for step in STEPS:
        i = step - 1
        day = ledger["history"][i]
        risk = result.features["risk"].iloc[i]
        fills = {f["symbol"]: f for f in account["fills"] if f["market_at"] == feed.sessions[i].open}
        orders = {o["symbol"]: o for o in day["intents"]}
        instruments = []
        for s in ROSTER:
            order, fill = orders.get(s), fills.get(s)
            instruments.append(dict(
                symbol=s, positives=number(signal.scores[s].iat[i]),
                cumulative=number(result.features["skipped_block_total"][s].iat[i]),
                base=number(result.features["base"][s].iat[i]), target=day["targets"][s],
                units=day["units"].get(s, 0), locked=day["locked"].get(s, 0),
                opening_fill=None if not fill else dict(side=fill["side"], units=fill["quantity"],
                                                       price=fill["price"], fee=fill["fee"]),
                next_order=order))
        rows.append(dict(step=step, decision_at=day["decision_at"], disposition=day["disposition"],
                         risk=number(risk.annual_volatility), scale=float(risk.scale),
                         target_cash=float(risk.target_cash), settled=day["settled_cash"], nav=day["nav"],
                         unsettled=day["unsettled"], receivables=day["receivables"], instruments=instruments))
    cfg = ledger["configuration"]
    return dict(commission_bps=cfg["commission_bps"], slippage_bps=cfg["slippage_bps"], proof=proof, rows=rows)


def simulate(source, feed, calendar):
    cases, views = {}, {}
    for name, stress in (("ordinary", False), ("triple", True)):
        result, ledger = replay_daily(feed, calendar, stress=stress)
        proof = check(feed, result, ledger, stress)
        bt = result.backtest
        features = {k: v for k, v in result.features.items()}
        features["positive_blocks"] = result.signals[PersistentBlocks.NAME].scores
        features["eligibility"] = result.signals[PersistentBlocks.NAME].weights
        proxy = dict(metadata=bt.metadata, held=bt.weights.values.tolist(),
                     turnover=bt.turnover.tolist(), fee=bt.costs.tolist(), slip=bt.slippage.tolist(),
                     returns=bt.returns.tolist(), equity=bt.equity_curve.tolist())
        cases[name] = dict(stages=registered_pipeline(stress=stress).component_versions(source["source_sha256"]),
                           decision={key: dict(columns=list(frame.columns),
                                               rows=[[number(x) for x in row] for row in frame.values])
                                     for key, frame in features.items()},
                           proxy=proxy, simulated_book=ledger, control=proof)
        views[name] = excerpt(result, ledger, proof, feed)
    require(cases["ordinary"]["decision"] == cases["triple"]["decision"], "cost-dependent strategy")
    return cases, views


def study(store, verify=None):
    def bind(kind, body, expected=None):
        if verify is None:
            key = store.put(kind, body)
        else:
            key = expected
        require(canonical(store.get(key, kind)) == canonical(body), kind)
        return key

    frozen = store.get(verify, "persistence_run") if verify is not None else {}
    source = sources()
    archive = bind("persistence_sources", source, frozen.get("archive"))
    feed, calendar = tape()
    recording = bind("persistence_fixture", feed.model_dump(), frozen.get("recording"))
    cases, views = simulate(source, feed, calendar)
    require(research_source_hash() == source["source_sha256"], "source changed during run")
    header = dict(schema=1, classification="synthetic-only", execution="disabled", protocol=PROTOCOL,
                  archive=archive, engine=source["source_sha256"], recording=recording)
    key = bind("persistence_run", dict(**header, results=cases, excerpt_sha256=digest(views)), verify)
    return dict(**header, run_id=key, cases=views)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True, help="Isolated evidence directory")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic", action="store_true")
    mode.add_argument("--verify", help="Repeat and compare every artifact against this run")
    cli.add_argument("--export", type=Path, help="New JSON path for the two synthetic excerpts")
    args = cli.parse_args()
    if args.verify is not None and not (args.root / "registry.sqlite").is_file():
        cli.error("Missing registry")
    report = study(Store(args.root), args.verify)
    if args.export:
        with args.export.open("xb") as out:
            out.write(canonical(report).encode())
    print(canonical(dict(run_id=report["run_id"], engine=report["engine"], excerpt=digest(report),
                         archive=report["archive"], recording=report["recording"],
                         controls={k: v["proof"] for k, v in report["cases"].items()})))


if __name__ == "__main__":
    main()
