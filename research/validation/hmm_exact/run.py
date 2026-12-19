"""Freeze and replay the exact historical FES six-equity HMM experiment."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROTOCOL = HERE / "protocol.json"
FREEZE_LOCATION = "research/validation/hmm_exact/study-freeze.json"
HISTORICAL = ROOT / "research/validation"
ENGINE = ROOT / "apps/engine"
sys.path[:0] = [str(ENGINE), str(HISTORICAL)]
FREEZE_INPUTS = [
    "research/validation/hmm_exact/" + s for s in ("protocol.json", "run.py", "inference.py", "frontier.py")
] + [
    "research/validation/" + s for s in
    ("protocol.json", "run.py", "results/daily.csv", "results/folds.json", "results/summary.json")
] + [
    "apps/engine/" + s for s in (
        "requirements.lock.txt", "qresearch/regimes.py", "qresearch/equity_account.py",
        "qresearch/cointegration.py", "qresearch/basket.py", "qresearch/research_validation.py",
        "qresearch/origins/regime/strategies/base.py", "qresearch/origins/regime/strategies/momentum.py",
        "qresearch/origins/regime/strategies/mean_reversion.py",
        "qresearch/origins/arbitrage/spread_builder.py", "qresearch/origins/arbitrage/signals.py",
    )
]


def canonical(obj):
    return (json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def protocol():
    return json.loads(PROTOCOL.read_text(encoding="utf-8"))


def local_freeze():
    return {
        "schema": "fes-hmm-exact-source-freeze-v1",
        "protocol": protocol()["schema"],
        "notice": "Local deterministic source/assumptions record; by itself not publication or timestamp proof.",
        "frozen_text_sha256": {
            p: sha256((ROOT / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in sorted(FREEZE_INPUTS)
        },
    }


def exclusive_write(path, payload):
    with path.open("xb") as output:
        output.write(payload)


def small_file(path, limit):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > limit:
        raise ValueError("Expected a bounded regular local file: " + path.name)
    return path.read_bytes()


def check_frozen(freeze_path, receipt_path):
    raw = small_file(freeze_path, 64_000).replace(b"\r\n", b"\n")
    if raw != canonical(local_freeze()):
        raise ValueError("Local study code/inputs differ from the source freeze.")
    receipt = json.loads(small_file(receipt_path, 8_000))
    expected = {"schema", "commit", "published_at_utc", "publication_url", "freeze_sha256"}
    if (not isinstance(receipt, dict) or set(receipt) != expected
            or receipt["schema"] != "fes-hmm-exact-publication-attestation-v1"
            or receipt["freeze_sha256"] != sha256(raw).hexdigest()
            or not isinstance(receipt["commit"], str)
            or not re.fullmatch(r"[0-9a-f]{40}", receipt["commit"])
            or receipt["publication_url"] !=
            "https://github.com/shprite21/flagship-financial-engineering-system/blob/"
            + receipt["commit"] + "/" + FREEZE_LOCATION):
        raise ValueError("Publication attestation does not identify the exact frozen GitHub file.")
    if (not isinstance(receipt["published_at_utc"], str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z",
            receipt["published_at_utc"])):
        raise ValueError("An explicit UTC publication timestamp is required.")
    published = datetime.fromisoformat(receipt["published_at_utc"].replace("Z", "+00:00"))
    if published > datetime.now(timezone.utc):
        raise ValueError("Publication timestamp cannot be in the future.")
    def tracked(path):
        return subprocess.run(
            ["git", "--no-replace-objects", "show", receipt["commit"] + ":" + path], cwd=ROOT,
            check=True, capture_output=True, timeout=15,
        ).stdout.replace(b"\r\n", b"\n")

    if tracked(FREEZE_LOCATION) != raw:
        raise ValueError("The named commit does not contain this freeze.")
    for path, fingerprint in json.loads(raw)["frozen_text_sha256"].items():
        if sha256(tracked(path)).hexdigest() != fingerprint:
            raise ValueError("A published source differs from its frozen fingerprint: " + path)
    return receipt


def check_private_inputs(snapshot, manifest, stud):
    for path, label, expected, limit in (
        (snapshot, "original adjusted-close snapshot", stud["panel"]["sha256"], 25_000_000),
        (manifest, "original source manifest", stud["panel"]["manifest_sha256"], 2_000_000),
    ):
        if path.resolve().is_relative_to(ROOT):
            raise ValueError("Private source files must stay outside this checkout.")
        if sha256(small_file(path, limit)).hexdigest() != expected:
            raise ValueError("Byte fingerprint failed: " + label)


def settings(study):
    cfg = study["grid"]
    trials = dict.fromkeys(product(cfg["posterior_ema_half_life_sessions"],
                                  cfg["desired_gross_marked_trade_fraction_nav"],
                                  cfg["hysteresis_consecutive_strict_argmax_sessions"]))
    if len(trials) != cfg["full_factorial_trials"]:
        raise ValueError("Preregistered full grid has a duplicate or missing trial.")
    return tuple(trials)


def trial_key(setting):
    h, minimum, m = setting
    return f"ema{h}-trade{round(minimum * 10000):03d}bp-confirm{m}"


def controlled_clock(probabilities, half_life, confirmation, threshold=.65):
    """Receive forward probabilities in close order, with no predictive backfill."""
    import numpy as np

    p = np.asarray(probabilities, float)
    if (p.ndim != 2 or p.shape[1] != 3 or not len(p) or not np.isfinite(p).all()
            or (p < 0).any() or not np.allclose(p.sum(axis=1), 1, atol=1e-10)
            or half_life <= 0 or confirmation < 1 or not .5 < threshold < 1):
        raise ValueError("Invalid forward posterior or clock parameters.")
    alpha = 1 - 2 ** (-1 / half_life)
    filtered = p.copy()
    mask = np.zeros(len(p), dtype=bool)
    confirmed = None
    pending = None
    streak = 0
    for i, decoded in enumerate(p):
        if i:
            filtered[i] = alpha * decoded + (1 - alpha) * filtered[i - 1]
        current = int(np.argmax(filtered[i]))
        if filtered[i, current] <= threshold or current == confirmed:
            pending, streak = None, 0
        elif current == pending:
            streak += 1
        else:
            pending, streak = current, 1
        if streak == confirmation:
            mask[i], confirmed = True, current
            pending, streak = None, 0
    return filtered, mask


def modeled_placebo(fits, fit_for_close, seed):
    """Draw training-model latent states and emissions, then causally filter; no OOS emissions."""
    import numpy as np
    from qresearch.regimes import BUDGETS, emissions, forward_step

    rng = np.random.default_rng(seed)
    refs = np.asarray(fit_for_close)
    result = np.zeros((len(refs), 3))
    latent_counts = np.zeros(3, dtype=int)
    labels = tuple(BUDGETS)
    for index, fit in enumerate(fits):
        indices = np.flatnonzero(refs == index)
        if not len(indices):
            continue
        transition = np.asarray(fit["transition"], float)
        start = np.asarray(fit["start_probabilities"], float)
        means = np.asarray(fit["means"], float)
        cov = np.asarray(fit["covariances"], float)
        order = [labels.index(fit["state_labels"][str(i)]) for i in range(3)]
        state = rng.choice(3, p=start)
        pseudo = []
        for k in range(len(indices)):
            if k:
                state = rng.choice(3, p=transition[state])
            latent_counts[order[state]] += 1
            pseudo.append(rng.multivariate_normal(means[state], cov[state], check_valid="raise"))
        log_emissions = emissions(np.asarray(pseudo), means, cov)
        q = start
        for j, day in enumerate(indices):
            q = forward_step(q, log_emissions[j], transition if j else None)
            result[day, order] = q
    return result, dict(zip(labels, map(int, latent_counts)))


def posterior_diagnostics(p, mask):
    import numpy as np

    states = p.argmax(axis=1)
    run_lengths = np.diff(np.r_[0, np.flatnonzero(states[1:] != states[:-1]) + 1, len(p)])
    return {
        "posterior_argmax_occupancy": [int((states == i).sum()) for i in range(3)],
        "mean_argmax_dwell": float(run_lengths.mean()),
        "argmax_switches": len(run_lengths) - 1,
        "mean_entropy_nats": float(-(p * np.log(np.clip(p, 1e-300, 1.))).sum(axis=1).mean()),
        "eligible_decisions": int(mask[:-1].sum()),
    }


def exact_replay(snapshot, manifest, publication, freeze_digest):
    import importlib.util
    from importlib.metadata import version

    import numpy as np
    import pandas as pd
    from threadpoolctl import threadpool_limits
    from qresearch.equity_account import funding_exposure, simulate_account
    from qresearch.regimes import BUDGETS, STRATEGIES, RegimeConfig, regimes
    from frontier import analyze_fee_grid, turnover_sharpe_frontier
    from inference import factorial_inference, grid_dsr

    spec = importlib.util.spec_from_file_location("historical_original", HISTORICAL / "run.py")
    original_runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original_runner)
    study = protocol()
    original = json.loads((HISTORICAL / "protocol.json").read_text(encoding="utf-8"))
    archive = json.loads((HISTORICAL / "results/summary.json").read_text(encoding="utf-8"))
    frame, provenance = original_runner.load_snapshot(snapshot, manifest, original)
    if (provenance["retrieved_utc"] != study["panel"]["retrieved_utc"]
            or provenance["is_point_in_time"] is not False
            or provenance["panel_sha256"] != study["panel"]["sha256"]
            or provenance["manifest_sha256"] != study["panel"]["manifest_sha256"]):
        raise ValueError("Original-period source identity does not match the protocol.")
    start = original["training_sessions"]
    assets = original["regime"]["assets"]
    dates, prices = frame.date.tolist(), frame[assets].to_numpy(float)
    expected_oos = study["panel"]["evaluation"]
    cfg = RegimeConfig(**original["account"], initial_train=start,
                       refit_every=original["regime"]["refit_every"],
                       iterations=original["regime"]["iterations"], seed=original["seed"])
    # Require original dependency identities before fitting; Python patch level is reported.
    versions = {key: version(key) for key in archive["libraries"]}
    if versions != archive["libraries"]:
        raise ValueError("Locked dependencies differ from the original archived run.")
    if ([dates[start], dates[-1], len(dates) - start] != expected_oos
            or [dates[0], dates[start - 1], start] != study["panel"]["formation"]
            or assets != study["panel"]["assets"]):
        raise ValueError("Panel does not cover the exact original calibration/evaluation cells.")
    wanted = pd.read_csv(HISTORICAL / "results/daily.csv")
    observed_dates = wanted.loc[(wanted.study == "regime") & (wanted.policy == "candidate"), "date"].tolist()
    if dates[start:] != observed_dates:
        raise ValueError("Panel does not cover the exact ordered archived evaluation dates.")
    with threadpool_limits(limits=1):
        refs = []
        modeled = regimes(cfg, dict(assets=assets, synthetic=False, currency="USD"), frame,
                          target_observer=lambda *arrays: refs.extend(arrays))
        hmm, equal = refs
        fits = modeled["fits"]
        if [row["last_date"] for row in fits] != study["panel"]["refit_at_decision_closes"]:
            raise ValueError("Regime refit clocks differ from the original archive.")
        fit_reference = json.loads((HISTORICAL / "results/folds.json").read_text(encoding="utf-8"))["regime"]
        if [(r["last_date"], r["first_eligible_fill"], r["observations"], r["cointegration"]["eligible"])
            for r in fits] != [(r["last_training_close"], r["next_eligible_fill"], r["observations"],
                                r["cointegration_eligible"]) for r in fit_reference]:
            raise ValueError("Archived fold origin, eligibility or training observations differ.")
        launch = start - 1
        filtered = modeled["results"]["HMM allocation"]["regimes"]
        if [row["date"] for row in filtered] != dates[launch:]:
            raise ValueError("No aligned decided-close posterior ledger.")
        p = np.array([[row[s] for s in BUDGETS] for row in filtered])
        fit_for_close = [row["fit"] for row in filtered]
        normed_signals = equal[launch:] / (funding_exposure(cfg) / 3)
        budget_matrix = np.asarray(list(BUDGETS.values()))
        original_id = sha256(canonical({
            "data": provenance["panel_sha256"], "dates": observed_dates,
            "design": freeze_digest,
        })).hexdigest()

        execution_counts = Counter()

        def simulated(target, fee, *, mask=None, band=0., gross=False, category="primary_or_fee"):
            execution_counts[category] += 1
            config = cfg.model_copy(update={"commission_bps": .4 * fee, "slippage_bps": .6 * fee,
                                            "annual_borrow_rate": 0. if gross else cfg.annual_borrow_rate})
            partial = study["grid"]["fraction_of_desired_share_delta_when_submitted"] if mask is not None else 1.
            account = simulate_account(prices, dates, target, STRATEGIES, assets, config, launch,
                                       decision_mask=mask, minimum_trade_fraction=band, target_trade_fraction=partial)
            ledger = original_runner.ledger(account, 0, .6 * fee)
            if ledger.index.tolist() != observed_dates:
                raise ValueError("Replay dates differ from the exact locked session list.")
            metric = account["metrics"]
            return {
                "net_cagr": metric["annualized_return"], "net_sharpe": metric["sharpe"],
                "annual_turnover": float(ledger.turnover.mean() * 252),
                "net_total_return": metric["total_return"],
                "max_drawdown_percent": metric["max_drawdown_percent"],
                "total_execution_cost": metric["commission"] + metric["slippage"],
                "total_borrow_cost": metric["borrow"],
                "annual_execution_cost_drag_bps": float(ledger.execution_cost_fraction.mean() * 252 * 10000),
                "annual_borrow_cost_drag_bps": float(ledger.borrow_cost_fraction.mean() * 252 * 10000),
                "accepted_rebalances": metric["accepted_rebalances"],
                "rejected_rebalances": metric["rejected_rebalances"],
                "executed_fee_bps": fee,
                "gross_no_borrow": gross,
                "mean_gross_exposure_fraction": float(np.mean([
                    r["gross_exposure"] / r["equity"] for r in account["equity"]
                    if r["equity"] > 0
                ])),
                "dates": observed_dates, "contract_id": original_id,
                "returns": ledger.net_return.to_numpy(),
                "turnover_path": ledger.turnover.to_numpy(),
            }

        def gated(posterior, control):
            h, frac, count = control
            ema, local = controlled_clock(posterior, h, count, study["grid"]["hysteresis_strict_probability"])
            mask = np.r_[np.zeros(launch, bool), local]
            target = np.zeros_like(hmm)
            target[launch:] = normed_signals * ((ema @ budget_matrix) * funding_exposure(cfg))[:, :, None]
            return target, mask, frac, posterior_diagnostics(ema, local)

        def report(r):
            return {k: v for k, v in r.items() if k not in ("dates", "returns", "turnover_path")}

        registered = study["grid"]["primary"]
        primary = (registered["ema"], registered["fraction"], registered["confirm"])
        lead = trial_key(primary)
        market_arm, common_mask, fraction, actual_diagnostics = gated(p, primary)
        strategies = {"hmm_daily": (hmm, None, 0.), "static_daily": (equal, None, 0.),
                      "hmm_sparse": (market_arm, common_mask, fraction), "static_sparse": (equal, common_mask, fraction)}
        memory = {}

        def evaluate_key(key, fee, gross=False):
            if (key, fee, gross) not in memory:
                target, mask, band = strategies[key]
                memory[key, fee, gross] = simulated(target, fee, mask=mask, band=band, gross=gross)
            return memory[key, fee, gross]

        # Full date-by-date replay against the preserved original records before a grid result.
        for arm, identity in (("static_daily", "baseline"), ("hmm_daily", "candidate")):
            reference = wanted[(wanted.study == "regime") & (wanted.policy == identity)]
            for fee, fld in [(0, "reexecuted_zero_bps_return"), (5, "net_return"), (10, "reexecuted_ten_bps_return")]:
                a = evaluate_key(arm, fee)
                if not np.allclose(a["returns"], reference[fld], rtol=0., atol=2e-8):
                    raise ValueError("Original daily replay does not reconcile the archived return path.")
                if fee == 5 and not np.allclose(a["turnover_path"], reference.turnover, rtol=0., atol=2e-6):
                    raise ValueError("Original daily replay does not reconcile the archived turnover path.")

        attempts = []
        registered_results = {}
        gross_points, net_points = [], []
        ordinary = study["account"]["ordinary_one_way_execution_bps"]
        daily_net = {a: evaluate_key(a, ordinary) for a in strategies}
        daily_gross = {a: evaluate_key(a, 0, True) for a in strategies}
        net_primary = {key: report(r) for key, r in daily_net.items()}
        gross_primary = {key: report(r) for key, r in daily_gross.items()}
        def matched(books):
            return factorial_inference(
                dates=observed_dates,
                arms={k: {"dates": r["dates"], "returns": r["returns"]} for k, r in books.items()},
            )

        primary_inference = matched(daily_net)
        primary_block = str(study["inference"]["primary_block_sessions"])
        for key in ("hmm_daily", "static_daily"):
            net_points.append(dict(arm_key=key, **report(daily_net[key])))
            gross_points.append(dict(arm_key=key, **report(daily_gross[key])))
        for setup in settings(study):
            key = trial_key(setup)
            summary = dict(trial_id=key, status="completed")
            try:
                if key == lead:
                    net = {k: daily_net[k] for k in ("hmm_sparse", "static_sparse")}
                    gross = {k: daily_gross[k] for k in ("hmm_sparse", "static_sparse")}
                    summary["clock"] = actual_diagnostics
                else:
                    target, mask, band, diag = gated(p, setup)
                    net = {k: simulated(t, ordinary, mask=mask, band=band, category="grid")
                           for k, t in (("hmm_sparse", target), ("static_sparse", equal))}
                    gross = {k: simulated(t, 0, mask=mask, band=band, gross=True, category="grid")
                             for k, t in (("hmm_sparse", target), ("static_sparse", equal))}
                    summary["clock"] = diag
                summary.update(net={k: report(r) for k, r in net.items()},
                               gross={k: report(r) for k, r in gross.items()})
                matched_grid = (primary_inference if key == lead else
                                matched({k: daily_net[k] for k in ("hmm_daily", "static_daily")} | net))
                # Publish the same registered block comparison for every completed trial,
                # including poor results, rather than only the apparent winner.
                summary["pointwise_matched_net_effects"] = {
                    name: {"delta_annual_sharpe": value["delta_annual_sharpe"],
                           "mean_net_bps_per_session": value["mean_net_bps_per_session"],
                           "block_sessions": int(primary_block),
                           **value["intervals_by_block_sessions"][primary_block]}
                    for name, value in matched_grid["effects"].items()
                }
                registered_results[key] = (net["hmm_sparse"]["returns"], None)
                for name in net:
                    net_points.append(dict(arm_key=key + "/" + name, **report(net[name])))
                    gross_points.append(dict(arm_key=key + "/" + name, **report(gross[name])))
            except (ValueError, FloatingPointError, np.linalg.LinAlgError) as exc:
                if key == lead:
                    raise
                reason = type(exc).__name__ + ": " + str(exc)
                registered_results[key] = (None, reason)
                summary.update(status="failed", reason=reason)
            attempts.append(summary)

        base_gross, old_gross = (daily_gross[k]["net_sharpe"] for k in ("hmm_sparse", "hmm_daily"))
        eligible_turnover = daily_net["hmm_sparse"]["annual_turnover"]
        gross_delta = None if base_gross is None or old_gross is None else base_gross - old_gross
        gate = study["success"]
        gate_pass = bool(eligible_turnover < gate["annual_gross_traded_notional_over_equity_strictly_below"]
                         and gross_delta is not None and
                         gross_delta >= gate["gross_sharpe_hmm_controlled_minus_hmm_daily_no_less_than"])
        def within_clock(left, right):
            return None if left is None or right is None else left - right

        actual_effect = within_clock(daily_net["hmm_sparse"]["net_sharpe"], daily_net["static_sparse"]["net_sharpe"])
        ghosts = []
        for i in range(study["placebo"]["replications"]):
            seed = study["placebo"]["seed_base"] + i
            try:
                ghost, occupancy = modeled_placebo(fits, fit_for_close, seed)
                target, mask, band, diagnostics = gated(ghost, primary)
                pair = {k: simulated(t, ordinary, mask=mask, band=band, category="placebo")
                        for k, t in (("hmm_sparse", target), ("static_sparse", equal))}
                ghosts.append({"seed": seed, "status": "completed", "clock": diagnostics,
                               "simulated_latent_occupancy": occupancy, "arms": {k: report(r) for k, r in pair.items()},
                               "within_clock_sharpe_gap": within_clock(pair["hmm_sparse"]["net_sharpe"],
                                                                      pair["static_sparse"]["net_sharpe"])})
            except (ValueError, FloatingPointError, np.linalg.LinAlgError) as exc:
                ghosts.append({"seed": seed, "status": "failed", "reason": type(exc).__name__})
        ghost_gaps = [g["within_clock_sharpe_gap"] for g in ghosts if g.get("within_clock_sharpe_gap") is not None]
        full_placebos = len(ghosts) == len(ghost_gaps)
        placebo = {
            "results": ghosts, "actual_within_clock_sharpe_gap": actual_effect,
            "finite_placebo_spreads": len(ghost_gaps),
            "reference_percentiles_05_50_95": np.quantile(ghost_gaps, [.05, .5, .95]).tolist() if ghost_gaps else None,
            "descriptive_add_one_exceedance": (1 + int(np.sum(np.array(ghost_gaps) >= actual_effect))) / (1 + len(ghost_gaps))
            if full_placebos and actual_effect is not None else None,
            "interpretation": "Fitted-model placebo reference, not an exact test or a forward trading run.",
        }
        fees = study["account"]["fee_grid_one_way_bps"]
        comparisons = [("hmm_daily", "static_daily"), ("static_daily", None),
                       ("hmm_sparse", "hmm_daily"), ("hmm_sparse", "static_sparse"), ("static_sparse", "static_daily")]
        frontier = [analyze_fee_grid(a, fees, evaluate_key, baseline_key=b) for a, b in comparisons]
        for curve in frontier:
            curve["matched_sessions"] = len(curve.pop("dates"))

        return {
            "schema": "fes-hmm-exact-retrospective-result-v1",
            "classification": study["status"], "observations": len(observed_dates),
            "freeze_publication_attestation": publication,
            "publication_verification": "operator-attested remote publication; verified local Git object and frozen source hashes",
            "original_source": {
                "snapshot_sha256": provenance["panel_sha256"], "manifest_sha256": provenance["manifest_sha256"],
                "retrieved_utc": provenance["retrieved_utc"], "is_point_in_time": provenance["is_point_in_time"],
            },
            "contract_id": original_id,
            "runtime": {"python": sys.version.split()[0], "packages": versions},
            "original_daily_ledger_matched": True,
            "fitting": {"folds": len(fits), "converged": sum(r["converged"] for r in fits)},
            "primary_trial_id": lead, "primary_gates": {
                "economic_hurdles_both_passed": gate_pass,
                "ordinary_fee_annual_turnover": eligible_turnover,
                "gross_reexecuted_sharpe_change_from_daily_hmm": gross_delta,
                "primary_net_cagr_positive": (daily_net["hmm_sparse"]["net_cagr"] is not None
                                              and daily_net["hmm_sparse"]["net_cagr"] > 0),
            },
            "primary_factorial_net": net_primary, "primary_factorial_gross": gross_primary,
            "paired_factorial_net": primary_inference,
            "paired_factorial_gross": matched(daily_gross),
            "grid_attempts": attempts, "distinct_filter_specs_attempted": len(attempts),
            "account_execution_attempts_including_fee_stress_and_placebos": dict(execution_counts),
            "placebo_pairs_attempted": len(ghosts),
            "grid_deflated_sharpe": grid_dsr(dates=observed_dates, trials=registered_results,
                                            expected_trial_ids=list(map(trial_key, settings(study))), primary_trial_id=lead),
            "net_frontier_fixed_ordinary_fee": turnover_sharpe_frontier(net_points),
            "gross_frontier_zero_all_costs": turnover_sharpe_frontier(gross_points),
            "fee_grid": frontier, "placebo": placebo, "limitations": study["limitations"],
            "source_data_or_return_paths_included": False,
        }


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="mode", required=True)
    freeze = sub.add_parser("freeze", allow_abbrev=False)
    freeze.add_argument("--output", type=Path, required=True)
    sub.add_parser("inspect", allow_abbrev=False)
    score = sub.add_parser("score", allow_abbrev=False)
    for name in ("snapshot", "manifest", "freeze", "publication-receipt", "output"):
        score.add_argument("--" + name, type=Path, required=True)
    flags = cli.parse_args(argv)
    try:
        if flags.mode == "freeze":
            receipt = canonical(local_freeze())
            exclusive_write(flags.output, receipt)
            print("Unscored freeze SHA-256: " + sha256(receipt).hexdigest())
        elif flags.mode == "inspect":
            study = protocol()
            print(canonical({"classification": "protocol only; not scored", "panel": study["panel"],
                             "registered_specs": list(map(trial_key, settings(study))),
                             "primary": study["grid"]["primary"], "economic_hurdles": study["success"]}).decode(), end="")
        else:
            if flags.output.resolve().is_relative_to(ROOT):
                raise ValueError("Keep the run output outside the repository.")
            if flags.output.exists() or flags.output.is_symlink():
                raise ValueError("Choose a new aggregate output file; existing results are not overwritten.")
            publication = check_frozen(flags.freeze, flags.publication_receipt)
            check_private_inputs(flags.snapshot, flags.manifest, protocol())
            result = exact_replay(flags.snapshot, flags.manifest, publication, publication["freeze_sha256"])
            exclusive_write(flags.output, canonical(result))
            print("Exact retrospective replay complete. Aggregate output written; no private panel or returns exported.")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
