# Cointegration: multiplicity and known-truth audit

The published KO/PEP study never cleared the formation gate. The later [spread-discovery study](../../performance/REPORT-v1.md#1--spread-discovery) already tested a broader universe with dependent false discovery control. This audit checks the archive independently of the original price loader, then exercises the selection and accounting mechanics on invented paths. These are separate sources; no invented ticker is an economic or market-data claim.

## Published archival check

Reconstruct 36 prespecified pair identities from six four-stock economic groups. Each of the ten formation samples has three saved z-score entry variants, but these reuse identical pair screens, so count each family only once. Recompute Benjamini–Yekutieli q-values from all 36 saved Engle–Granger p-values in each fold. Verify the combined gate against each saved stability flag and reconcile the saved 5 bp outer result:

| Unique pair tests | Nominal p < .05 | Stability passes | BY q ≤ .05 | Joint passes | Accepted outer rebalances |
| --- | --- | --- | --- | --- | --- |
| 360 | 23 | 218 | 0 | 0 | 0 |

The unchanged result is cash, zero net P&L and no defined Sharpe. This is a replay of **derived archive arithmetic only**: it does not re-estimate Engle–Granger or the stability flags from raw prices, attest execution metadata, or turn an inspected historical period into a new holdout. BY controls the intended per-formation family conditional on valid underlying p-values; this is not a global guarantee across discovery pipelines or repeated folds. The separate Johansen/factor work is not part of this pair family.

## Synthetic controls

The fixed seed generates 24 invented instruments in six four-instrument groups, with a common random-walk component and independent walks except for two explicitly planted stationary residuals in the mixed fixtures. The 36 pair identities, orientations, cost assumptions, and split are fixed in code. Run three paired scenarios: all-null, two planted alternatives persistent, and the same mixed path with one residual turning into a drifting random walk in the last 126 sessions. The two mixed cases have identical first 504 prices. These examples check implementation and regime-break failure modes, not the empirical false-discovery rate.

The main comparison fits 378 formation observations and freezes pair and hedge selection. The next 126 observations are reserved and never used to re-screen or tune those arms; as part of normal causal signal calculation, pre-holdout observations can warm the trailing z-score. Nominal p<.05 plus stability, BY q≤.05 plus stability and cash share the final 126 opportunity dates, at most one pair per group, equal share of 25% target gross, fixed lookback 20/entry 2/exit 0.5, next-close whole-share accounting, and predeclared base/stress commission, slippage and borrow. Neither a selection nor a hypothetical fill creates execution eligibility; no dated stock-loan/liquidity records are supplied. The gate can miss a planted signal as well as reject a null. In these frozen fixtures the pair selected to break was not chosen by the BY arm, so its break cannot test the risk of a funded BY position. The nominal arm did select it. The code retains that miss rather than moving the break to an admitted BY pair.

The audit also calls the **unmodified original nested Basket implementation** on a prescribed known fixture pair, not the best-performing pair. Its inner Optuna TPE trials, status, selected parameters and held-out account are retained. The original path may refit base weights using the full pre-test sample once selection is complete. The synthetic portfolio comparison does **not** invoke Optuna per pair; the archived historical dynamic-pair experiment used its own fixed threshold grid and never selected an eligible dynamic-pair threshold. These facts cannot support a claim that the original optimizer produced positive historical results.

## Locked synthetic result

Dollar figures below are modeled mark-to-market account P&L on invented prices, not market returns.

| Scenario | Nominal / BY joint selections | Nominal net base / stress | BY net base / stress |
| --- | ---: | ---: | ---: |
| All null | 1 / 0 | −$1,613.78 / −$1,762.32 | $0.00 / $0.00 |
| Mixed, persistent | 2 / 1 | +$1,258.24 / +$1,056.02 | +$1,061.55 / +$866.76 |
| Same mixed formation, one held-out break | 2 / 1 | +$107.80 / −$95.17 | +$1,061.55 / +$866.76 |

The cash control was $0 across all scenarios; all executable screen counts were zero. The original nested fixed-pair demonstration completed seven trials and pruned five, with base-cost net +$3,400.74 fixed vs +$3,739.88 tuned on the generated path. It verifies that original selection actually ran, not that tuning improves economic results elsewhere. Both misses and losses remain in the report.

## Reproduce

From the repository root using the pinned FES environment:

```sh
python -B research/validation/stat-arb-multiplicity/audit.py > /tmp/fes-stat-arb-audit.json
python -B research/validation/stat-arb-multiplicity/audit.py --verify /tmp/fes-stat-arb-audit.json
python -B -m pytest -q -p no:cacheprovider apps/engine/tests/test_stat_arb_multiplicity_audit.py
```

Verification compares a reconstructed source-versioned result in the same numerical environment. These commands neither fetch prices nor use credentials. For market validation, supply authorized point-in-time prices, corporate actions, membership and borrow/liquidity, preserve disclosed research-search history, and use a timestamped and genuinely reserved evaluation. The [same-issuer challenger on the separate research branch](https://github.com/shprite21/flagship-financial-engineering-system/tree/4ae0f8b/research/engine-improvements/cointegration) remains prospective; no previously observed market sample is used here as confirmation.
