# Four-system research review

Reviewed 19 December 2026. The headline comparison uses the closest costed study of each system with inspectable results. Changing the objective, simulator or universe changes the claim. All trading evidence here is historical or synthetic. [Next research prompt](#next-research-prompt)

## Regime

The strongest 5 bp cadence in the [filtered HMM study](../research/performance/results/regime-v1/results.json) made decisions every 21 sessions. From 2021 through 2025, net Sharpe rose from −0.140 to **0.592**, CAGR from −0.85% to **+3.03%** and maximum drawdown improved from −11.99% to −6.87%. Annual turnover fell 69% from 25.99× to 8.06×. Both lower costs and different holdings contributed. At 20 bp CAGR remained +1.80%.

Static budgets on the same schedule earned 0.516 Sharpe. The paired daily return difference had an interval of −0.67 to +1.32 bp. With a common 5% volatility target, static led 0.626 to 0.571. The evidence supports testing less frequent trading. It leaves the HMM's incremental contribution unresolved.

A [different long-only regime allocation](../research/allocation/README.md) earned **+10.53% CAGR and 0.927 Sharpe** against 9.64% and 0.870 for the pooled model. Equal weighting led both at +17.67% and 1.461. Keep those numbers separate from the three-sleeve HMM.

## Stat-arb

The [standalone spread control](../research/performance/run_controls.py) uses Johansen weights on KO, XOM, JPM, MSFT, JNJ and WMT. Three of ten expanding [fits](../research/performance/results/controls-v1/fits.json) qualified. Over 1,255 sessions with 21-session decisions, next-close execution and 3% annual borrow, the [ledger](../research/performance/results/controls-v1/daily.csv) compounds to **+0.731% total**, +0.146% CAGR, 0.082 Sharpe and −2.805% maximum drawdown. Only 152 daily returns were nonzero. A descriptive 95% circular block interval for mean daily return spans −0.35 to +0.54 bp (20 sessions, 9,999 draws, NumPy default_rng seed 1729, truncated to 1,255 days). It excludes no selection bias.

| One-way cost | 0 bp | 2 bp | 5 bp | 10 bp | 20 bp |
| --- | ---: | ---: | ---: | ---: | ---: |
| Five-year basket return | +1.22% | +1.03% | +0.73% | +0.26% | −0.73% |

[KO/PEP](modules/stat-arb.md) failed all ten screens. In [broader discovery](../research/performance/REPORT-v1.md), 23 of 360 pair tests passed nominally and none passed the combined stability and multiple-testing screen. The separate PCA strategy earned +1.36% CAGR at 2 bp and −0.59% at 5 bp. Neither demonstrates profitable pair selection at the primary cost.

**Synthetic check.** The [new share-class protocol](https://github.com/shprite21/flagship-financial-engineering-system/tree/4ae0f8b415c9f557e1a4a733963e9f0d5bf9799d/research/engine-improvements/cointegration) lacks the six required share classes in the retained reference panel. I tested its ability to distinguish deliberately mean-reverting spreads from random walks. Each of 20 seeds generated three artificial pairs with a common log random walk and opposite halves of an AR(1) spread. Common and spread innovations had standard deviations of 1.5% and 1.2%. Weekdays are artificial labels. Each run used 378 formation, 126 tuning and 126 scoring observations. No external preregistration occurred.

With persistence 0.8, all 20 optimized paths were positive after 5 bp and 3% borrow, averaging **+1.78%** against +1.61% fixed. Doubling both costs left +1.51% against +1.37%. With persistence 1, three of 20 random-walk panels still triggered trades. Including cash, mean optimized returns were +0.025% base and −0.007% stressed. This small control experiment measures behavior under assumed dynamics. It provides no estimate of share-class profitability. [All outcomes](../research/performance/synthetic-pairs.csv) · [Generator](../research/performance/check_synthetic_pairs.py)

## Derivatives

The [original 64 paired paths](modules/derivatives.md) measured open inventory. Hedging reduced delta RMSE from 482.57 to 219.99 shares while mean marked P&L fell from −$1,458 to −$2,836. The [later simulator](https://github.com/shprite21/flagship-financial-engineering-system/tree/4ae0f8b415c9f557e1a4a733963e9f0d5bf9799d/research/engine-improvements/market-making) uses price-sensitive customers and liquidates both sides. Compare only within that simulator.

| Synthetic family | Fixed hedged | Cost-aware mean cash P&L and 95% interval | Delta RMSE |
| --- | ---: | ---: | ---: |
| A, 48 paths | −$8,559 | **+$1,734** [+$1,475, +$1,982] | 72.0 shares |
| B, 48 paths | −$8,590 | **+$1,641** [+$1,430, +$1,856] | 72.6 shares |
| Adverse flow and jumps, same 96 seeds | −$17,457 | **−$1,346** [−$1,633, −$1,073] | 75.1 shares |

Halving customer willingness left just +$102. Under adverse flow, stale quotes let customers trade selectively after large moves. The worst 5% averaged a $4,159 loss against a $3,000 limit. The candidate failed stress validation.

## Risk

On the [same 1,508 five-stock forecasts](../research/performance/results/risk-v1/results.json), filtered history reduced 95% quantile loss from 0.001416 to 0.001220. The joint VaR/ES score improved by 0.275 (lower is better, adjusted difference interval −0.824 to −0.022). Breaches numbered 74 vs 75 Gaussian. Realized loss and forecast ES on each model's own breach dates averaged $2,341 vs $2,282 and $2,461 vs $1,779 respectively per $100,000. Those dates differ.

At 99%, breaches moved from 38 to 17 against 15.08 expected. [Block-length sensitivity](../research/performance/results/score-sensitivity-v1/results.json) leaves the joint result uncertain. On a [different 2026 industry proxy](https://github.com/shprite21/flagship-financial-engineering-system/tree/4ae0f8b415c9f557e1a4a733963e9f0d5bf9799d/research/engine-improvements/risk), 95% coverage improved but joint loss worsened by 0.0423 over 209 dates. Forecast accuracy is the objective here.

## Branch and source audit

GitHub heads at review time follow. All six non-main FES heads shared identical performance and allocation directories (Git trees 00c5ea0 and bc8277a).

| FES branch | Commit | Relevant evidence |
| --- | --- | --- |
| main | b1e0f25 | Original four comparisons |
| research/performance-enhancement-20261208 | 2b1d747 | Cost sweeps, isolated sleeves, risk models and allocation |
| dot/fes-four-engine-research-20261219 | 4ae0f8b | Quote experiment, share-class protocol, netting study and industry proxy |
| dot/fes-monument-master-expansion-20261219 | 8c8f778 | Synthetic entropy diagnostics and paper rehearsal |
| dot/fes-monument-windows-goal-20261219 | 09f54f9 | Also includes NSE daily research on a different problem |
| dot/fes-verification-upgrade-20261219 | c2b6439 | Verification tooling |
| dot/monument-decision-replay-20261219 | 0ed0696 | Synthetic option decision replay |

Local main 58cf784 and research 7c3e6db were ahead of their remotes. Neither supplied a stronger comparable study. The [financial-engineering source](https://github.com/shprite21/financial-engineering/tree/6c21f24c370ffe1d5de208f22039964354b21f13) had one branch, main. Project 01 labels its 1.62 Sharpe illustrative. Project 02 supplies charts and code without a committed scored basket ledger. Project 03's $3,983.73 simulation is a single run. Project 04 demonstrates synthetic 21-day stress. These do not supersede matched FES evaluations.

**Verification.** The [independent verifier](../research/performance/verify_results.py) passed with `--private` across 17 experiments and 57,693 distinct records, including SQL and archive checks. The four-engine archive passed 22 focused tests. One market-making freeze test rejected the original runtime and path representation. Windows Python 3.12.14 / NumPy 2.5.2 differed from Python 3.12.16 / NumPy 2.3.5. A separate development run selected the same policy (width 1.5, trigger 90, target 40). Validation returned +$1,734, +$1,639 and −$1,346 rounded. The published means above retain the original runtime. This replay reuses the same seeds.

To reproduce the extra checks from the FES root, use a fresh output directory and the engine environment.

```powershell
$dir = ".data/review-$([guid]::NewGuid())"
New-Item -ItemType Directory $dir
git archive -o "$dir/source.tar" 4ae0f8b apps/engine research/engine-improvements research/validation research/execution research/performance/results/regime-v1
tar -xf "$dir/source.tar" -C $dir
$py = "apps/engine/.venv/Scripts/python.exe"
& $py -B research/performance/check_synthetic_pairs.py $dir > "$dir/pairs.csv"
$study = "$dir/research/engine-improvements/market-making/study.py"
& $py -B $study develop > "$dir/local.json"
& $py -B $study validate --freeze "$dir/local.json" > "$dir/replay.json"
```

## Next research prompt

> Work in Flagship Financial Engineering System. Read AGENTS.md, docs/implementation.md, this review, the original protocols and commit 4ae0f8b. Preserve existing results and keep execution disabled. Seek positive net performance that survives realistic costs. Log all trials, including failures and cash. Treat every inspected period and seed as development data.
>
> 1. Prioritize cointegration. Reproduce the six-stock Johansen ledger and KO/PEP rejection. Compare them with GOOGL/GOOG, FOXA/FOX and NWSA/NWS using authorized synchronized prices, exchange calendars, corporate actions and dated borrow. If data are missing, identify the exact gaps. Use the archived 378/126 split, Holm and stability gates, 24 trials per eligible pair and at least four completed validation episodes. Maximize the worse net return across 5/10 bp one-way costs and 3/6% annual borrow. Freeze weights and rules before scoring 126 untouched sessions against cash and fixed 20/2/0.5. Require positive net results under both costs and report paired uncertainty, trade count and concentration. Preserve cash when no candidate qualifies.
> 2. For options, test one lagged volatility and jump filter that widens or withdraws stale quotes. Set thresholds on development seeds only. Freeze new disjoint seeds and retain matched, thin-demand, higher-cost and toxic-flow scenarios. Require positive lower bounds for cash P&L and improvement over both controls in every required scenario. Preserve the archived activity, delta, default and $3,000 tail-loss gates.
> 3. Compare the 21-session HMM with static budgets at matched 5% risk using point-in-time membership, next-eligible-bar execution and full cost sweeps. Separate turnover savings from allocation effects. For risk, freeze filtered and Gaussian forecasts on the same book before outcomes and score 95% joint loss as primary. Predefine horizon and statistical power before collecting observations.
> 4. Save data fingerprints, dated decisions, fills, costs, rejected trades, seeds and code versions. Independently reconcile ledgers, test look-ahead and missing-data failures, and report paired block intervals with multiple-testing controls. Return a reproducible table with baseline, candidate, uncertainty, worst stress and verdict. Preserve a failed result whenever the evidence fails a gate. Never replace a holdout after viewing it.
