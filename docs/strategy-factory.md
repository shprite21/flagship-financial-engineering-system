# Quant Strategy Factory · synthetic development campaigns

The local factory wraps the existing FES catalogue, research pipeline, and drifting-weight backtester. It is a batch workflow, not a new evaluator or a replacement for [project validation](single-strategy-lifecycle.md).

## Use

From `apps/engine`, in an environment with the engine installed:

```sh
python -B -m research.strategy_factory --profile /path/to/new-profile plan --preset starter
python -B -m research.strategy_factory --profile /path/to/new-profile run <campaign-id> --limit 12 --seconds 120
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

Only known catalogue IDs, five-to-250-session lookbacks, supported cadences and explicit positive cost assumptions are accepted. The DSL cannot specify executable code, brokers, or provider data. Axis order and duplicate values cannot create new canonical variants; more than 1,024 unique candidates is rejected before registration. The campaign pins the engine/source identity, the development-data hash, normalized configuration and every candidate ID before evaluation. Run one CLI process per profile. Repeating a run resumes from retained terminal trial receipts; a materially changed source/data/runtime requires a new campaign. A scheduling budget stops new admissions at trial boundaries, not mid-calculation. Interrupting the process preserves completed database records and leaves an uncommitted trial pending. Expected unscorable outcomes are retained as failures, not deleted or ranked. `status --export` returns the full immutable plan and terminal trial records from the profile, in registered order.

All inputs are the repository's seeded 8-asset demo. Only its first 720 sessions are passed to the research pipeline; 252 setup sessions are excluded from headline metrics. The reserved 180 observations are out of scope. Each case has 468 scored development dates, long-only exposure, a one-session execution lag, base costs and a doubled-cost replay on the same pre-trade targets. Research metrics and friction use the existing evaluator and include same-sample turnover, commission and slippage diagnostics. The factory does not decide which candidate to validate, reveal a holdout, or authorize execution.

## Measured local CLI evidence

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
