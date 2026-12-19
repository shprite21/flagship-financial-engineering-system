# HMM turnover study: fixed controls and paired inference

This is a separate exploratory robustness study. It does not replace or promote the original
historical HMM evidence or change how the existing strategy UI generates its daily targets.
The existing engine fits once and supplies read-only copies of its causal HMM and static
target paths. The study verifies that the unchanged daily paths reconcile to the existing
engine run before reporting alternatives.

## Reproduce

From `apps/engine` in the locked FES environment:

```powershell
python -m qresearch.regime_turnover --synthetic
python -m qresearch.regime_turnover --french-zip $localFiveIndustryDailyZip `
  --sha256 5c06d24b3212e57f38428a2abf2869fcf61f674026b76faeba5f3c8ac8c3afa9
```

The second mode requires the matching original ZIP, not its uncompressed CSV. Obtain it
separately from the [Kenneth R. French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/data_library.html),
which permits academic-style summaries but prohibits data redistribution. Do not put the raw
archive or daily returns in the repository. The runner selects only the daily value-weighted
five-industry block and the fixed calendar span 2019 through 2025; it rejects missing values
and malformed or unordered dates. Industry total returns are compounded to hypothetical
unit-price paths for the existing account simulator. These are revised research portfolios,
not stock quotes, verified point-in-time holdings, or executable shares. The runner never
contacts a provider, changes a strategy, or places an order.

## Frozen comparison rules

- An expanding three-state HMM starts after 252 sessions, refitting every 126 from known-close
  observations. The target choices, evidence periods and fee stresses are fixed, not picked
  from the best realized arm. Both budget arms receive the same causal signals.
- Daily, 5% sleeve-weight L1 no-trade band, 5-session minimum interval between *decision*
  closes, 25% causal smoothing, and the joint control are compared. They do not guarantee a
  holding time per asset. A band compares to the previous accepted target, not a liquidity estimate
  or the position's drifting market weights. Suppressed decisions do not submit a fresh resize.
- Targets are sized from the prior decision close in whole proxy units and cannot fill before
  the next observed close. Comparing 0×, 1× and 3× commission/slippage preserves constant annual
  short borrow. The base assumptions are 2 bp commission, 3 bp adverse slippage, and 3% short
  borrow; these are illustrative, not broker measurements.
- Each arm uses the same initial funding and account rules. Report observed net P&L, net Sharpe,
  drawdown, accepted/rejected rebalances, executed turnover and average gross exposure. Exposure
  can change across controls and budget arms, so the difference is not an alpha estimate.

## Inference

The primary contrast is joint control minus daily HMM at 1× costs. It uses the annualized Sharpe
difference on paired, identical net return dates. Resample joint date blocks, then recompute
both Sharpes inside each draw. The 20-session circular-block percentile interval is primary;
10 and 40 sessions are assumption sensitivities. Also report paired mean-return differences
in bp/session. An interval crossing zero does not establish a benefit. Multiplying a Sharpe
difference by `sqrt(T)` is not a significance test: the two returns share observations,
correlated positions, time dependence and different volatility estimates. The intervals
are conditional on fixed fitted paths, are not multiplicity adjusted, and can be sensitive
to dependence and historical revisions. No claim of independent validation or deployment
readiness follows from this experiment.

## Observed public proxy (2020–2025 evaluation only)

[Aggregate replay receipt](../research/validation/results/regime-turnover-french5.json).
The 2019 inputs initialize the accounts. The first decision close was 2019-12-31 and the
first eligible execution was 2020-01-02; there are 1,508 paired evaluation returns through
2025-12-31. All 12 model fits reached likelihood tolerance. Two local CLI executions
with different outer thread limits produced identical account and inference metrics;
only two related forecast aggregates differed by approximately 2.2e-16.

| Cost (per side) | Budget/control | Net total return | Net Sharpe | Annual gross turnover |
| --- | --- | ---: | ---: | ---: |
| 5 bp | HMM daily | -5.02% | -0.113 | 25.03x |
| 5 bp | HMM combined | +14.88% | +0.470 | 9.97x |
| 5 bp | Static combined | -9.21% | -0.322 | 10.59x |
| 15 bp | HMM daily | -18.13% | -0.525 | 25.02x |
| 15 bp | HMM combined | +8.07% | +0.274 | 9.97x |

At 5 bp, combined minus daily HMM gained 0.583 Sharpe (paired conditional 20-session
95% interval [0.170, 1.014]) and 1.244 bp/session ([0.312, 2.215]). The 10- and 40-session
Sharpe intervals also excluded zero on this proxy, as did the compared 20-session interval
at 15 bp ([0.396, 1.249]). Gross exposure is not matched. The HMM downside forecast was
slightly worse than the training-frequency control (Brier 0.24958 vs 0.24875); the allocation
result should not be interpreted as an improvement in probability forecasts. In the synthetic
mechanics run the combined account still lost money after costs and its paired interval
crossed zero. Positive public-proxy evidence is exploratory, not the original six-equity
study, a preregistered forward result, tradable net performance, or a policy promotion.
