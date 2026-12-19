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

The matched HMM advantage shrank from +0.360 to +0.077 Sharpe. The archived
slow-cadence paired 95% interval was [−0.458, +0.620]. The difference-in-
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
contrasts within each resample. An interval spanning zero is not proof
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
