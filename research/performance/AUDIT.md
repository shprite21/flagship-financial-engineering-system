# Performance research audit — 2026-12-08, version 1

## Preserved baseline

Work uses `research/performance-enhancement-20261208`. The checkout was already dirty;
existing edits remain intact. `baseline-manifest.json` identifies 177 source, protocol,
and result files. Their exact bytes are retained privately under
`.data/performance-baseline-v1/source-and-results.zip`. Never overwrite this archive.

The independent historical verifier passed: four ledgers, 1,255 sessions, five cost
treatments, source fingerprints and chronological fold boundaries. A fresh execution
of `research/validation/run.py` reproduced both regime net metric dictionaries exactly
(static Sharpe -0.5000792671; HMM -0.1401027861). KO/PEP remained flat.
`research/execution/measure_models.py` reproduced the entire stored risk/derivatives
JSON exactly. Replays are in the private baseline directory, separate from originals.
Small negative HMM EM likelihood changes remain disclosed by the estimator.

## Architecture and reuse

Inspected validation runners/ledgers, execution measurements, the six retained lab
inventory, engine cointegration/HMM/account/pricing/simulation implementations,
Evidence experiment index, paper service and module methodologies. GitHub inventory
confirms the primary and secondary repositories and source projects. FES is canonical;
the old consolidation document's Terminal V2 path is historical. Source laboratories
already contain factor research, covariance stresses and numerical pricing. Reuse the
FES whole-share account and bounded Evidence pipeline; do not create parallel products.

The sentiment repository already provides matched models, purged one-to-five-hour
labels, archives and offline model replay. Its recent manifest uses publication-time
availability, not first-seen availability. Retrospective scraped text and model vintage
cannot substantiate prospective NLP alpha. Preserve its negative findings.

## Weakness attribution and ordered work

| Priority | Module | Origin of weakness | Planned experiment / safeguard |
|---|---|---|---|
| 1 | Common validation | Previously inspected histories; incomplete global trial accounting | Register all specifications before runs; explicit exploratory labels; purging, dependent inference and future perturbation tests |
| 2 | Tail risk | Constant rolling covariance, light tails, unconditional coverage emphasis | Matched rolling Gaussian/historical/t/EWMA/filtered/block forecasts; joint VaR/ES scores and conditional calibration |
| 3 | Regime allocation | Turnover and borrow costs, weak sleeves, fixed state/budget design | Matched exposure/cost grid; independent sleeves; simple controls; causal rebalance and no-trade rules |
| 4 | Spread selection | Single ineligible pair; unavailable historical short/liquidity eligibility | Formation-only economic families, dependent FDR, stability diagnostics, nested selection; fail closed on production eligibility |
| 5 | Derivatives | Fixed hedge threshold ignores risk/cost state | Common-random-number policy frontier; unchanged pricing/accounting; new seed partitions and liquidation costs |
| 6 | Portfolio allocation | Estimation error; insufficient matched chronological comparisons | Common-universe allocators with identical costs, constraints and schedules |
| 7 | Sentiment | Sparse sampling and retrospective availability | First-seen feature contract, missingness and quality gates, matched multi-target ablations; no paid collection |
| 8 | Prospective evidence | No established strategy-attributable forward record | Frozen candidate registration, replay/recovery checks, pending 30/60/90-session reports; no activation |

## Data and claim boundaries

The retained US price snapshot is available at `C:/quant/paper/data/processed/adj_close.csv`
and its hash matches the original protocol. These are revised adjusted prices for a
surviving universe, not a point-in-time security master. No inspected historical period
is an untouched confirmatory holdout. Historical borrow inventories, historical bid/ask
and reliable contemporaneous NLP ingestion receipts have not been established.
Missing inputs must remain blockers for associated claims, not synthetic replacements.
New simulation seeds can test simulation generalization, never real-market profitability.
Forward observation periods cannot be manufactured or completed immediately.

## Reproduce the audit

From the FES root, with `apps/engine/.venv/Scripts/python.exe`:

```text
research/validation/verify.py
research/validation/run.py --snapshot C:/quant/paper/data/processed/adj_close.csv --manifest C:/quant/paper/data/manifest.json --output NEW_PRIVATE_DIRECTORY
research/execution/measure_models.py --prices C:/quant/paper/data/processed/adj_close.csv --out NEW_PRIVATE_RESULT.json
```

This audit records completed baseline work, not completion of the performance upgrade.
