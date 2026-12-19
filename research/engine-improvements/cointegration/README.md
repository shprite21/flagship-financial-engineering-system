# Prospective same-issuer share-class cointegration

**Status: no historical profitability claim.** KO/PEP failed its formation gate in all 10 published folds. The [later 36-pair study](../../performance/REPORT-v1.md#1--spread-discovery) found no funded trades for dynamic pairs, Johansen baskets or Kalman pairs at modeled base cost. The surviving price-only PCA residual path was net negative. The corresponding price inputs are private. Do not treat those already observed years as a fresh holdout.

This challenger chooses a small ex-ante research universe: [Alphabet](https://abc.xyz/investor/faqs-and-general-information/) GOOGL/GOOG, [Fox](https://investor.foxcorporation.com/establishment-of-fox/) FOXA/FOX and [News Corp](https://newscorp.com/wp-content/uploads/2025/10/News-Corp-2025-Annual-Report.pdf#page=41) NWSA/NWS. All pairs are shares in one issuer, not just industry peers. The designated orientation is Class A on the left. Rights and relative supply differ; common issuer does not guarantee stationarity or convergence. This is a fixed sample, not an exhaustive eligible universe. There is no download, broker access or live execution.

- **Formation only:** last 504 consecutive common development sessions, split into 378 formation and 126 validation. Fit Engle–Granger on formation, keep all three pairs in the Holm 5% family, require the FES AR(1) stability screen and a long/short hedge with absolute net exposure no more than 20% of gross. Freeze formation weights rather than re-fit the spread after selection. Missing/constant series cannot win.
- **Inner validation only:** 24 seeded Optuna TPE trials per admitted pair. Lookbacks 15–60 (step 5), entry 1.5–3.0 (step 0.25), exit 0.25–0.75 (step 0.25). The scoring objective is worst net return across 2 + 3 bp commission/slippage and 3% annual borrow versus 4 + 6 bp and 6% borrow. Require positive net P&L and at least four completed episodes under both assumptions. If nothing passes, freeze cash. Preserve all trials, reasons and fixed thresholds.
- **Execution proxy:** FES shifted rolling z-score and next-close, whole-share account with collateral and 25% gross target; resize only on state transition, not daily. Reject all legs together if underfunded. Pre-schedule liquidation at the final close. This prices a simulated round trip and does not establish borrow availability, spreads, liquidity, market impact, entitlement handling or achievable fills. Read the trade and cash ledger; do not count leg fills as episodes.
- **Holdout:** compare the frozen challenger to same-hedge 20/2/0.5 and zero-yield cash on matching dates; no new selection, tuning or replacing the holdout. Report both costs, P&L, costs, drawdown, episode counts, and descriptive paired circular-block intervals (5 sessions, 3,999 draws) for mean daily spreads. A positive point estimate is not proof; treat a nonpositive net outcome, poor stressed results, or an interval crossing zero as no convincing validation. No auto-promotion.

## Reproduce

Use the normal FES engine dependencies. Prepare an authorized locally retained adjusted-close CSV with exactly `date,GOOGL,GOOG,FOXA,FOX,NWSA,NWS`. Each row must be a common regular session; check that no session is missing in the 504-row development input against the dated Nasdaq calendar before freezing. Record its provider, vintage, adjustment convention, rights and calendar in `--source` or an externally retained referenced manifest. Unreconciled corporate actions, unavailable borrow and unapproved data make the output a research price proxy only. Use `--classification synthetic` for generated fixtures.

Select 60–126 consecutive prospective Nasdaq sessions. Save the actual ISO dates as a JSON array in order. Anchor development at the last available regular close before the registered test; no gap between the anchor and the first scheduled session. Record the actual calendar source before observing test prices. Do not enter an already viewed period or trim the holdout to improve the result. The runner checks date order, non-overlap and exact session match, but cannot attest that the supplied dates and files reflect the market or that they were not previously inspected. If the market calendar unexpectedly changes, invalidate the registration rather than quietly changing the dates.

```sh
python research/engine-improvements/cointegration/study.py freeze \
  --development /private/development.csv --calendar /private/holdout-sessions.json \
  --classification authorized-price-proxy --source "Dated authorized manifest reference" \
  --output /private/frozen.json
```

Record the printed SHA-256 **outside the experiment**, with a trusted timestamp **before the first holdout session** (for example, in a researcher-controlled signed registration). File hashes establish identity, not that the registration existed earlier. Do not give the scorer a digest computed after seeing the holdout.

After every registered session has closed, supply the exact full holdout as a separate CSV with the same columns.

```sh
python research/engine-improvements/cointegration/study.py score \
  --freeze /private/frozen.json --registered-digest <registered-sha256> \
  --development /private/development.csv --holdout /private/holdout.csv \
  --output /private/scored.json

python -m pytest -q research/engine-improvements/cointegration/test_study.py
```

No authorized panel is shipped. Demo paths and unit tests verify mechanics only, not positive market returns.
