# Quant Strategy Factory · synthetic development campaigns

The local factory wraps the existing FES catalogue, research pipeline, and drifting-weight backtester. It is a batch workflow, not a new evaluator or a replacement for [project validation](single-strategy-lifecycle.md).

## Use

From `apps/engine`, in an environment with the engine installed:

```sh
python -B -m research.strategy_factory --profile /path/to/new-profile plan --preset starter
python -B -m research.strategy_factory --profile /path/to/new-profile run <campaign-id> --workers 6 --limit 12 --seconds 120
python -B -m research.strategy_factory --profile /path/to/new-profile leaderboard <campaign-id> --limit 10
python -B -m research.strategy_factory --profile /path/to/new-profile status <campaign-id> --export
```

Supply `plan --grid /path/to/grid.json` instead of a preset for an explicit policy surface:

```json
{
  "strategies": ["moving_average_trend", "rsi_reversal"],
  "lookbacks": [20, 63, 126],
  "rebalances": ["weekly", "monthly"],
  "regimes": [false, true],
  "commission_bps": 2,
  "slippage_bps": 3
}
```

Only known catalogue IDs, five-to-250-session lookbacks, supported cadences and explicit positive cost assumptions are accepted. The DSL cannot specify executable code, brokers, or provider data. Axis order and duplicate values cannot create new canonical variants; more than 1,024 unique candidates is rejected before registration. The campaign pins the engine/source identity, the development-data hash, normalized configuration and every candidate ID before evaluation. Run one CLI owner per profile; a SQLite lock prevents competing runs and releases on process termination. Use one worker by default or opt in to up to six spawned workers. A worker evaluates a small set of cadences with matching pre-trade inputs, using the same FES backtester and one BLAS thread. Only the owner writes trial receipts. To resume, run the same campaign again; already committed candidate IDs are not recomputed. A changed source/data/runtime requires registration of a new campaign. A scheduling budget stops new worker admissions, then drains the groups already admitted. Interruption preserves receipts that were committed; uncommitted trials remain pending. Expected unscorable outcomes are retained as failures, not deleted or ranked. `status --export` returns the full immutable plan and terminal trial records from the profile, in registered order.

All inputs are the repository's seeded 8-asset demo. Only its first 720 sessions are passed to the research pipeline; 252 setup sessions are excluded from headline metrics. The reserved 180 observations are out of scope. Each case has 468 scored development dates, long-only exposure, a one-session execution lag, base costs and a doubled-cost replay on the same pre-trade targets. Research metrics and friction use the existing evaluator and include same-sample turnover, commission and slippage diagnostics. The factory does not decide which candidate to validate, reveal a holdout, or authorize execution. Status counts distinct net-return hashes for both costs, and counts paired hashes separately from evaluated configurations. The leaderboard sorts same-sample net returns under doubled costs, with base net return and candidate ID as tie-breaks. Identical base and stress paths appear once with all equivalent configuration IDs. Zero-turnover or invalid-score cases do not rank. These are descriptive development rankings, not independent tests, proof of alpha, or a deployment decision.

## Earlier serial smoke check

Linux, OpenBLAS limited to one thread, Python 3.12.16, NumPy 2.5.2, pandas 3.0.5, Pydantic 2.13.5, SciPy 1.18.1. The benchmark used an isolated temporary profile, seed 7 and engine-source fingerprint `ff8139ff31aded2b4a08b0515ab519750d803eb2487937f5de0ce285ad41d21a`. Development data SHA-256: `e328864a282357bf80c593db066fb0f8b96a96bca0ad9feda104e294c239b059`.

| Command on the same profile | Observed outcome |
|---|---|
| `plan --preset throughput` | 1,008 unique candidate plans registered in 0.317335 s. No backtests in this timing. |
| `run <id> --limit 12 --seconds 80` | 12 first-in-order costed trials completed; 0 failed; 18.000306 s (39.999/min). |
| `run <id> --limit 4 --seconds 60` | 4 additional costed trials completed, with no repeat of the first 12; 0 failed; 5.785089 s (41.486/min). |
| `status <id>` | 16 completed, 0 failed, 992 pending. The sample contains the first enumerated variants, not a representative claim for all catalogue families. |

The throughput target of 1,000 actual evaluations in 10 minutes was **not demonstrated**. Timings do not imply a speedup or predict throughput at a different scale. No raw market data or large generated artifacts are checked in. The automated tests also exercise rejected DSL and budget inputs, retained failure status, cancellation/resumption, stale source rejection, reserved-data isolation, and real costed backtests.

```sh
python -B -m pytest -q -p no:cacheprovider tests/test_strategy_factory.py
```

## Six-worker benchmark

The expanded sample was registered independently of the earlier smoke check: all eight catalogue strategies, lookbacks 20/63/110, both regime settings, and daily/weekly/monthly rebalances at fixed base commission/slippage of 2/3 bps. The measured source fingerprint was `7e6dc7ef56f9d5f2ac234526e44fe7ebd278e7c7c30df910bf072ca9870c3c7e`; development data matched the earlier hash. Linux/Python 3.12.16, NumPy 2.5.2, pandas 3.0.5, Pydantic 2.13.5, SciPy 1.18.1; `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`. Use this input with `plan --grid`:

```json
{"lookbacks":[20,63,110],"rebalances":["daily","weekly","monthly"],"regimes":[false,true]}
```

| CLI step | Measured result |
|---|---|
| Register this grid | 144 generated, 144 unique, 0 evaluated. Registration: 0.227526 s. |
| `run <id> --workers 6 --limit 72 --seconds 180` | 72 attempted and completed, 0 failures, 45 distinct paired net-return paths. 61.526543 s. |
| Repeat the same run command | 72 additional attempted and completed, 0 failures, 0 pending. 47.898836 s. |
| Combined run results | 144 costed candidate pairs in 109.425379 s, about 79 candidates/minute. 97 exact distinct paired paths and 47 duplicates. |
| `leaderboard <id> --limit 6` | 96 distinct eligible paths, 6 zero-turnover configurations excluded, no invalid scores. No holdout opened. |

Registration is not evaluation. Each evaluated configuration runs a base-cost and a doubled-cost backtest. Exact distinct return paths are not independent strategies or statistically validated alpha. This benchmark uses one machine, and the earlier narrow serial check is not a controlled speed comparison. The measured sample does not demonstrate 1,000 completed costed evaluations in 10 minutes.

Seven tests passed. They include exact matching serial and two-worker receipts/leaderboards on the same input, resume, profile-lock rejection, deterministic duplicate grouping, minimum turnover, budget/cancellation and no use of the reserved suffix.

## Full 1,008-configuration benchmark

On the same isolated source and runtime, create a separate fresh profile and run:

```sh
python -B -m research.strategy_factory --profile /path/to/fresh-full-profile plan --preset throughput
python -B -m research.strategy_factory --profile /path/to/fresh-full-profile run <campaign-id> --workers 6 --limit 1008 --seconds 600
python -B -m research.strategy_factory --profile /path/to/fresh-full-profile leaderboard <campaign-id> --limit 10
```

Campaign `abeca360c4aac46f1662b415071154dc9e9211b26b4c452e9b8bf49c019c5945` generated and registered 1,008 unique configurations in **0.212264 s**; registration did not evaluate any. All **1,008 were attempted and actually evaluated at both costs**. The run exited zero with 1,008 terminal rows and independently counted 1,008 distinct registered candidate IDs, no failed trials, no pending configurations and stop reason `exhausted`. Engine-reported time was **480.672768 s (8m 0.7s, 125.824 configurations/min)**; elapsed wall time from launching the run command to its finished receipt was about **484.7 s** including Python startup.

There were **633 distinct paired scored paths** and **375 duplicate paired paths**. The leaderboard separately left **632 distinct eligible paths** after excluding 54 zero-turnover configurations; those exclusions collapse one distinct paired path. It had no invalid-score exclusions. The run receipt SHA-256 as emitted by the CLI was `9f8d4c307e0dcb5b4e17a333ce57604a3abcb9a1ed43e1c8da596a74b6a9c7fa`.

See the [compact measurement receipt](strategy-factory-benchmark.json). The run used concurrent workers on the shared Linux cloud computer while other project verification was active, not the user's workstation. This is one measured pass of the target of 1,000 **costed configurations** in 10 minutes for this synthetic workload. It is not 1,000 distinct behaviors, independent statistical trials, a native Windows benchmark, evidence of alpha, or a throughput guarantee for larger or real panels.
