# Flagship Financial Engineering System · engineering plan

See the [December 12 progress review](goal-checkpoint-2026-12-12.md) for the engineering scorecard, deployment evidence and open dependencies. The [remaining-work prompt](remaining-work-prompt.md) continues the full specification from that checkpoint.

The audit began on 5 December 2026 using local main at `58cf784cba2c7c5acbedafd0c59f59978057fa6d` and the existing uncommitted learning and workstation work. The first implementation and its validation were completed on 6 December.

| Research package | Contents |
| --- | --- |
| [Capability audit](engine-capabilities.md) | Source evidence, maturity, gaps, dependencies and acceptance conditions for the 45 requested areas |
| [External research](engine-references.md) | Domain rankings, source locations, weighted comparisons, licensing and integration decisions |
| [44-project catalogue](engine-catalogue.md) | Primary sources, inspected methods, release evidence and project-specific adoption decisions |
| [Data and architecture](engine-architecture.md) | Provider constraints, Groww accounting, versioned interfaces, deployment and research workflow |
| [Implementation and reproduction](macro-regime-validation.md) | Shipped actions, mathematical definitions, measured results, workflow and limitations |
| [Next implementation brief](engine-implementation-brief.md) | Ordered engineering backlog and executable handoff |
| [Finalized implementation prompt](unified-implementation-prompt.md) | Complete 33-section specification and the priority order for the flagship |
| [Historical allocation](dated-allocation.md) and [published profitability](published-profitability.md) | Dated constituents and releases, four matched policies, five annual factor tests, observed results and replay instructions |

## Decision

The existing Python registry already connected FRED vintages, filtered regime estimation, portfolio allocation, whole-share accounting and immutable replay. At audit time the macro rule selected the sample from its first and last eligible observations and rejected interior gaps. A revision could make an old observation appear fresh. The HMM exported a posterior after seeing the current close and lacked a scored forecast of an observable event. FRED dates have day precision, and retrospective regime probabilities can use future information. [FRED real-time periods](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html) · [statsmodels probability conventions](https://www.statsmodels.org/stable/generated/statsmodels.tsa.regime_switching.markov_regression.MarkovRegression.predict.html)

The teaching case accounted for all 75 decisions, including 28 fallback decisions. The HMM's mean Brier score was 0.247506 against a baseline of 0.247136 across 1,255 historical sessions. The subsequent Dow energy study used dated membership and payroll releases in three disjoint windows at two cost levels. Its paired interval included zero. A separate SEC filing study missed its registered profitability threshold. Each result remains available in the terminal. [Forecast scores](macro-regime-validation.md) · [Dated allocation](dated-allocation.md) · [Profitability results](published-profitability.md)

## Outcomes and acceptance

| Horizon and priority | Qualitative goal | Quantitative acceptance target | Dependency and decision |
| --- | --- | --- | --- |
| This cycle · critical | Explain exactly what the allocation rule knew, including missing and revised releases | 100% of requested observed decision bars accounted for, identical dates and fees for both policies, zero premature fills, no changed earlier decisions under a later revision, complete offline replay | Use the existing as-of archive and account. Teach the timing convention with a deterministic two-asset monthly scenario. |
| This cycle · critical | Interpret a filtered state separately from a forecast whose outcome can be observed | Probability vectors sum to one within 1e-12, one score per available next observation, zero training-end predictions scored on the same close, HMM and baseline Brier scores on identical dates | Reuse fitted Gaussian marginals, state transition matrix and training window. Never grade an inferred label against itself. |
| 30 days · critical | Make the first real research claim reproducible from its source | Freeze at least one authorised price panel and one real vintage archive, preregister one sample, baseline and threshold, rerun in a clean process, publish coverage plus all null or negative findings | Instrument identities, known corporate-action basis and recorded release availability. Use only data that permits the intended research use. |
| 90 days · high | Decide if macro or regime conditioning earns a place in allocation | Run static, macro-only, regime-only and joint policies on the same holdings universe and costs across at least three disjoint forward test windows. Retain all trials and report net return difference, drawdown, turnover, uncertainty and costs at 1× and 2× | Establish time-varying universe and benchmark membership, predeclare thresholds, isolate label overlap and report missing coverage. |
| 6 months · high | Explain the impact on a private portfolio and reproduce two derivations independently | Reconcile one complete statement interval to source precision with zero unexplained cash/position differences. Reconcile daily attribution to P&L within the supported currency precision. Record two dated, unassisted submissions and reassess after at least 14 days | Actual ledger, benchmark and hypothetical rebalances carry separate identities. Personal outcomes require actual submissions. |
| 12 months · conditional | Defend a narrowly scoped strategy paper and numerical-finance study | Reproduce one frozen study on a clean environment and one independently checked curve/pricing convergence experiment. Report runtime, tolerances and data rights, plus a counterexample or failed specification for each | Add advanced pricing, multi-curve risk or acceleration only when an existing experiment needs it and can verify it. |

The horizons are development targets. Personal mastery and incremental investment value each require their own evidence. No minimum Sharpe, investment return or number of winning folds is a release gate.

## Delivery order

1. Audit registered actions, model code, tests, integration surfaces and historical source manifests. Compare suitable external implementation patterns and record adoption decisions.
2. Freeze the benchmark conventions above. Add versioned outputs alongside the existing accounts, actions and artifact store. Expose the decision ledger and proper scoring rule through the same research workspace.
3. Run known-answer, future-perturbation, calendar/missingness, account, export and replay checks. Verify the rendered workflow at desktop and mobile sizes with a recoverable failure.
4. Use the same controls on licensed historical observations. Decide promotion on the research evidence, including uncertainty and negative outcomes. Keep the broker boundary read-only.
