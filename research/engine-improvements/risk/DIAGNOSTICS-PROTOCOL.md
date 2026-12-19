# Frozen extension: one-day VaR/ES diagnostics, research only

This extends the prior [registered industry-proxy run](PROTOCOL.md) at source
commit `4ae0f8b`. It reuses the five equal-dollar value-weighted US industry
portfolios, history and dates, $100,000 illustrative NAV, 95% one-day tail,
252-observation window, .94 / 60-observation RMS filter, and published scoring
rules. Require the exact October 2026 archive
`5c06d24b3212e57f38428a2abf2869fcf61f674026b76faeba5f3c8ac8c3afa9`.
2020–25 is retrospective; 2026-01-01 through 2026-10-31 is a **reused** later
comparison, not untouched or prospective evidence. The source is revised-vintage
research proxy evidence, not the original private book or traded P&L.

Report all five predecessor arms without changes and one additional comparator:
`filtered_student_t_94_df6`. Use the same .94 filter and trailing residual
mean/sample covariance as the matched filtered Gaussian, which is its primary
shape control. For each simulated multivariate observation, multiply the common
Gaussian innovation vector by `sqrt((6-2)/X)` for one independent shared
`X ~ chi-square(6)`. This preserves innovation covariance in theory. Use the
predecessor Gaussian draws and an independent scale stream (seed 53023).
The degrees of freedom are fixed, not estimated from the data. No current or
later realized return is an input. Exponentiated Student-t log returns do not
have a finite positive price moment; this comparator is only for the bounded
upside of **loss** on this fully long portfolio, not a price, expected return
or general short/levered portfolio model. Report paired FZ0 changes against
both Gaussians with 5/20-observation uncertainty and all arms; lower is better.
No model selection or promotion from this panel.

Define a hit as realized loss strictly greater than forecast VaR. Report
approximation-sensitive diagnostics without treating non-rejection as adequate:

- Kupiec likelihood ratio on the full hit count, with exact Binomial(p=.05)
  likelihood-ratio-ordered p-value; this p-value assumes iid hits.
- Christoffersen first-order independence LR from consecutive pairs of dated
  source observations within each fold, using conditional exact permutation
  inference (given total hits, all binary placements are equally likely under
  iid hits). This does not test every form or lag of dependence. Report counts
  n00/n01/n10/n11 and run counts, never concatenate folds or insert weekends.
  Flag null expected transition cells below five; zeros in cells are valid.
  With fewer than two hits or non-hits, report insufficient independence
  information instead of manufacturing an LR or p-value.
- Conditional coverage compares the specified .05 likelihood with first-order
  transition likelihood using the same n-1 transitions on both sides, so the
  first hit is conditioned on rather than counted twice. Report LR and a
  fixed-seed 9,999-draw iid Bernoulli reference conditional on the first bit
  (seed 53024, plus-one p-value). Inference can flag joint failure even when
  independence alone lacks information; report that distinction. Exact VaR
  ties are counted as non-hits, flagged and suppress VaR inference since a
  continuous strict-hit nominal null may not apply in the presence of atoms.
- The ES diagnostic is an unconditional test of the mean of the paired
  loss-space identification residual `ES - VaR - max(loss - VaR, 0)/.05`.
  Nonzero residual can reflect VaR misspecification, not ES alone. A negative
  mean points to understated tail risk, positive to overstated risk, conditional
  on VaR being adequate. Report block-centered two-sided and underestimation
  p-values plus basic 95% intervals, with the prior circular contiguous blocks
  (5/20 observations; same registered 2,000 draws and seed 53022). Preserve
  serial dependence within blocks under weakly dependent, roughly stationary
  moment assumptions; circular joins, structural breaks, effective tail sample
  size, and forecast-estimation dependence limit inference. Withhold inference
  when there are fewer than 10 breaches, fewer than 5 hit runs, a VaR tie, or
  degenerate block means. Never substitute an iid t-test or imply a sparse
  diagnostic passed. These are marginal diagnostics, not a formal joint
  VaR/ES test or a regulatory backtest.

All p-values are individual, unadjusted, and descriptive on the reused panel.
This module cannot change production risk, execution, provider settings or
account records. Publish aggregate evidence only, not raw observations.
