# Does regime information add value after controlling turnover?

## What is already known

The [archived cadence study](../../performance/REPORT-v1.md) contains an older
matched 2 × 2 that changes rebalance frequency only. In the same 1,255 sessions
at 5 bp commission plus slippage per traded dollar (2 + 3 bp), both accounts
improved when they traded every 21 sessions rather than daily.

| Allocation | Daily net Sharpe | 21-session net Sharpe | Daily turnover | 21-session turnover |
| --- | ---: | ---: | ---: | ---: |
| Equal budgets | −0.500 | +0.516 | 26.96× | 7.65× |
| Filtered HMM | −0.140 | +0.592 | 25.99× | 8.06× |

The matched HMM advantage shrank from +0.360 to +0.077 Sharpe. Recomputed from
the archived paths, the slow-cadence paired 95% interval was [−0.458, +0.620]. The difference-in-
differences was −0.283, with a joint paired 20-session block 95% interval
of [−0.792, +0.221]. These are pointwise, not simultaneous intervals. The 21-session arms missed the proposed 5×
turnover objective. This is evidence that the rebalance cadence mattered
in the older experiment, not that regime information is useless. It is
also not the proposed probability smoothing, drift buffer, hysteresis
and same-transition placebo study.

## Exact follow-up and interpretation

Use the six original price series and their common formation history,
the same fixed sleeves, the same expanding three-state fit and forward
filter, the same $100,000 simulated account rules, and January 4, 2021
through December 31, 2025. Reconcile the two original 5 bp raw paths
before interpreting new results. The archived price history was already
studied: freezing this specification before the new grid prevents
parameter selection on newly computed outputs, not prior exposure or
sample-selection bias.

There are four main cells for each controlled configuration:

| Budget rule | Raw | Controlled |
| --- | --- | --- |
| Equal | Equal budget across the same three sleeves at eligible closes | Equal budget using the **same confirmation clock** and same trade buffer as the controlled HMM |
| HMM | Filtered posterior sizes the same three sleeves | Causally smoothed posterior supplies sizing; confirmation and buffer control actual submissions |

Both controlled books first test the gross marked size of the full desired
trade against the band. Once admitted, they trade **50% of each signed
whole-share change**, rounded toward zero. Raw cells target the full
change. The interaction compares this joint intervention, not any one lever.

The equal-controlled arm does **not** become a label-blind control: it
gets the HMM's opportunity clock but not its sizing. This choice matches
the timing opportunity and tests the incremental benefit of sizing
conditional on that clock. Report:
1. controlled HMM minus controlled equal (the direct sizing comparison);
2. raw HMM minus raw equal (the original regime comparison);
3. HMM controlled minus HMM raw and equal controlled minus equal raw;
4. the interaction `(HMM controlled − equal controlled) − (HMM raw − equal raw)`.
   The interaction asks whether introducing the controls changes the
   HMM advantage; it is not the controlled advantage itself.

Use the three fixed half-lives, three bands, and three confirmation
lengths (27 Cartesian combinations, including failed/flat trials).
The primary comparison is fixed before examining results, not selected
from the best Sharpe. Empirical inference uses joint date-block
resampling of matched return arrays and recomputes nonlinear Sharpe
contrasts within each resample. The 20-session pointwise intervals are retained
for every completed grid cell, not just the primary. An interval spanning zero is not proof
of equivalence. Use the placebo distribution as a diagnostic, not
an exact randomization test. Preserve the difference between the
training-fitted transition matrix and **realized** placebo timing,
turnover, and exposure. Approximate deflated Sharpe does not remove
serial dependence, incomplete prior search history, or selection bias;
show both the full registered trial count and the method's limitations.

The operational test (turnover strictly below 5×, gross Sharpe at most
0.10 below raw HMM) is separate from statistical evidence of regime
sizing. A cash-flat or unmeasurable Sharpe does not meet it. Report
cost drag, the Pareto frontier, and observed break-even brackets from
separate execution runs; do not assume cash-constrained fills are the
same at different fees. The older +0.12 sensitivity removed execution
cost but kept borrow and used the old policy. It isn't a mathematical
ceiling on a different policy's net Sharpe.

## Original inputs stay local

The published derived ledgers do not uniquely recover the price panel,
counterfactual asset targets, accepted quantities, or placebo outcomes.
The original `adj_close.csv` and matching `manifest.json` must be
available locally and match the original fingerprints. The
[original study instructions](../README.md#reproduction) describe the
retained filenames. No substitute price panel, fresh vendor download,
public proxy, or historical receipt can certify the exact run. Keep
both source files and detailed execution/account outputs out of Git.

## Run the frozen study

From the repository root with the original locked engine environment, inspect the
protocol and the already published archival comparison without opening any
private inputs:

```sh
python research/validation/hmm_exact/run.py inspect
python research/validation/hmm_exact/archive_check.py
```

For the new study, keep the two original private files and the supplied
publication attestation outside this checkout. Fetch the exact branch so
Git recognizes the immutable publication commit. Invoke the locked engine
Python from the repository root, substituting your private local paths:

```powershell
& 'apps/engine/.venv/Scripts/python.exe' research/validation/hmm_exact/run.py score `
  --snapshot 'C:/path/to/private/adj_close.csv' `
  --manifest 'C:/path/to/private/manifest.json' `
  --freeze 'research/validation/hmm_exact/study-freeze.json' `
  --publication-receipt 'C:/path/to/private/FES-HMM-Factorial-Publication-Receipt.json' `
  --output 'C:/path/to/private/hmm-factorial-aggregates.json'
```

Don't generate a new freeze to bypass a mismatch. The freeze pins the policy
grid, formal accounting, inference, dependency lock, and archived controls.
The attestation gives the exact GitHub commit containing that freeze and the
observed publication clock. The offline runner checks the Git object and every frozen source at that
commit, but it cannot independently establish GitHub publication from a
local object. Use the attestation created after verified remote publication;
a self-written time or unpublished commit is not independent proof.
The scorer validates hashes and matches the old daily return paths (0, 5, 10 bp)
and 5 bp turnover before evaluating new cells. It writes a new aggregate file
only, with no private price rows, position paths, or daily returns. Expect an
offline batch, not an interactive request: all 27 configurations, distinct fee
re-executions, and 64 placebo pairs are retained. Re-executed fees can alter
whole-share quantities. Report break-even as exact tested zeroes or adjacent
tested fee brackets, not an interpolated root.

The new factorial remains unscored until both original inputs are matched.
The archival comparator is useful immediately and is already separate from the
new experiment.
