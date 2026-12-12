# Research upgrade completion checklist

The objective remains the full attached ten-phase research upgrade. These checkpoints
record implementation state; passing a small test suite does not complete a phase.

| Phase | Implemented and measured so far | Still required before completion |
|---|---|---|
| 0 Audit | Dedicated branch; baseline source/results archive; exact strategy and risk/derivative baseline replay; secondary original 42,460 predictions replayed with original package environment | Complete source/data inventory and central registry of existing and proposed experiments |
| 1 Spreads | Economic groups, dated eligibility contract, EG/BY/OU/Hurst/stability diagnostics, rolling/Kalman hedges, PCA family; nested five-family price-only comparison | Broader stability/break tests, meaningful independent observation/holding/factor metrics, sensitivity, point-in-time and execution blockers documented against requirements, integration and publication |
| 2 Regimes | Causal rebalance/smoothing/target bands, covariance alternatives; 50 matched arm/cost specifications | Independent sleeve evaluation, additional requested sleeve hypotheses and controls, volatility/exposure attribution, break-even costs, persistence/hysteresis/state-count research where justified, stronger paired inference |
| 3 Hedging | Six policies, 11,520 paired scenario trials with separated seeds, liquidation adjustment, numerical optimality test | Full risk/P&L/inventory/cost objective, adverse-selection/latency sensitivity, uncertainty and convergence interpretation, Greek/C++ regression, frontier publication |
| 4 Risk | Eight models, matched 1,508-day 95/99 forecasts, joint scores, ES identification residual, coverage tests; integrated action | Multi-day evaluation with overlap-aware inference, EVT sufficiency, marginal/component and concentration/stress diagnostics, MC convergence and publication |
| 5 Allocation | Ten common-constraint methods, three windows, five costs, 150 executed specifications | Paired/subperiod inference, factor/concentration/weight-stability attribution, covariance/mean estimation sensitivity, integration and publication |
| 6 NLP | Exact old replay; first-seen/scoring contract; 150 multi-target fits on matched 1–5-hour origins; timing audit shows no timely posts | Distribution shift/calibration diagnostics, ARIMA/boosting and volatility baselines where justified, provenance/quality protocol, integration and publication; contemporaneous sentiment remains a genuine data blocker |
| 7 Validation | Purged/embargoed nested split utility, BY adjustment, block intervals, future perturbation tests | Global immutable trial registry; HAC, deflated Sharpe, PBO applicability; parameter/subperiod/cross-universe/factor checks; unseen/prospective confirmation protocol |
| 8 Prospective | Existing frozen deployment/append-only ledger/replay architecture inspected | Verified full paper regression, inactive research candidate registration, frozen source/parameters, honest 30/60/90-session report templates; no activation or fabricated observations |
| 9 Publication | Raw derived trials and result JSONs for six module families; some integrated actions | Full provenance/source snapshots, independent verifier, publication-quality figures, interface result integration, replay and actual browser acceptance |
| 10 Report | Audit and work plan | Detailed versioned report, complete before/after comparisons and classifications, accurate RESUME_EVIDENCE.md, final nine-point summary |

## Preserved unsuccessful work

- `spreads-v1` is rejected: PCA dollar-return loadings had incorrect scaling. Its
  trial/result bytes remain; `spreads-v2` uses the corrected factor projection.
- The secondary repository's venv launcher refers to a removed runtime. Running
  its original package directory under the available Python reproduced 42,460
  predictions exactly. Using the newer FES sklearn produced boosting differences;
  that mixed-environment replay was not accepted as baseline reproduction.
- An initial full-engine test run made no further progress after early failures and
  was interrupted. A verbose rerun with traceback timeout records the blocking test.
- CVXPY's default native canonicalization backend is unavailable. Its supported
  `CVXPY_DEFAULT_CANON_BACKEND=SCIPY` ran all six engineering tests successfully.

No candidate has been activated; no real-money or broker-connected workflow was enabled.
