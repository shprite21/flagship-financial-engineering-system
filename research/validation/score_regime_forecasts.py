"""Score the existing six-equity protocol on its frozen, previously examined panel."""
import argparse
import copy
import json
import platform
from pathlib import Path

import numpy as np
from run import HERE, digest, load_snapshot
from evidence.storage import digest as record_digest
from qresearch.regimes import RegimeConfig
from qresearch.service import ACTIONS, PROVENANCE


def verify_scores(summary, reference_path):
    """Permit numerical noise only in fitted scores and bootstrap endpoints."""
    reference = json.loads(reference_path.read_text(encoding="utf-8-sig"))
    candidate = copy.deepcopy(summary)

    def extract_scores(record):
        values = list(record.pop("paired_mean_improvement_95"))
        groups = [record["metrics"], *(record["annual"][year] for year in sorted(record["annual"]))]
        for group in groups:
            values.extend(group.pop(field) for field in ("hmm_brier", "baseline_brier"))
        values.append(record["metrics"].pop("baseline_minus_hmm_brier"))
        return np.asarray(values, dtype=float)

    expected, actual = extract_scores(reference), extract_scores(candidate)
    if candidate != reference:
        raise ValueError("Experiment identity, dates, counts, diagnostics or environment differ")
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-12)
    return dict(verified=True, largest_absolute_score_difference=float(np.max(np.abs(actual-expected))),
                absolute_score_tolerance=1e-12)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--verify", type=Path, help="Compare against an archived result")
    parser.add_argument("--output", type=Path, help="Write the summary as UTF-8 JSON")
    args = parser.parse_args()
    protocol = json.loads((HERE/"protocol.json").read_text())
    frame, source = load_snapshot(args.prices, args.manifest, protocol)
    settings = protocol["regime"]
    config = RegimeConfig(initial_train=protocol["training_sessions"], refit_every=settings["refit_every"],
                          iterations=settings["iterations"], seed=protocol["seed"], **protocol["account"])
    result = ACTIONS["hmm-multi-strategy"][1](config, dict(assets=settings["assets"], currency="USD", synthetic=False), frame)
    scores = result["results"]["Next-session downside forecast"]
    rows = scores["observations"]
    improvements = np.array([r["baseline_brier"]-r["hmm_brier"] for r in rows])
    bootstrap = protocol["bootstrap"]
    block = bootstrap["block_sessions"]
    rng = np.random.default_rng(bootstrap["seed"])
    samples = []
    for _ in range(bootstrap["replications"]):
        starts = rng.integers(len(rows), size=(len(rows)+block-1)//block)
        indices = ((starts[:,None]+np.arange(block))%len(rows)).ravel()[:len(rows)]
        samples.append(improvements[indices].mean())
    annual = {}
    for year in sorted({r["date"][:4] for r in rows}):
        subset = [r for r in rows if r["date"].startswith(year)]
        annual[year] = dict(n=len(subset), hmm_brier=float(np.mean([r["hmm_brier"] for r in subset])),
                            baseline_brier=float(np.mean([r["baseline_brier"] for r in subset])))
    summary = dict(study="next-session-downside-v1", event="strictly negative equal-weight mean log return",
        protocol_sha256=digest(HERE/"protocol.json"), panel_sha256=source["panel_sha256"],
        manifest_sha256=source["manifest_sha256"], first=rows[0]["date"], last=rows[-1]["date"],
        chronology_sha256=record_digest([[r["origin_date"], r["date"], r["fit"], r["negative_return"]] for r in rows]),
        assets=settings["assets"], synthetic=False, point_in_time=source["is_point_in_time"],
        captured_utc=source["retrieved_utc"], formation_first=source["formation_first"], formation_last=source["formation_last"],
        configuration=config.model_dump(exclude={"history_id"}), metrics=scores["metrics"], annual=annual,
        paired_mean_improvement_95=np.quantile(samples,[.025,.975]).tolist(), bootstrap=bootstrap,
        converged_fits=sum(f["converged"] for f in result["fits"]), fits=len(result["fits"]),
        declining_final_likelihood_above_1e_6=[f["last_date"] for f in result["fits"]
            if len(f["log_likelihood"]) > 1 and f["log_likelihood"][-1]-f["log_likelihood"][-2] < -1e-6],
        python=platform.python_version(), dependencies=PROVENANCE["dependencies"],
        regime_source=PROVENANCE["source_hashes"]["regimes.py"], runner_sha256=digest(Path(__file__)),
        limitations=["Previously examined history and a surviving six-equity universe with retrospectively adjusted closes.",
                     "Paired circular-block intervals condition on this fitted sequence and an approximately stationary loss differential."])
    verification = verify_scores(summary, args.verify) if args.verify else None
    rendered = json.dumps(summary, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(rendered+"\n", encoding="utf-8")
    print(json.dumps(verification) if verification else rendered)


if __name__ == "__main__":
    main()
