# FES quantitative research upgrade · v1

13 December 2026 · Research branch `research/performance-enhancement-20261208`

**Decision.** Advance filtered historical simulation to a prospective shadow comparison. Retain equal weighting as a paper control. The strongest controlled economic improvement was cheaper synthetic hedging. The historical equity studies do not establish tradable alpha. [Audit](AUDIT.md) · [Experiment inventory](registry.json) · [Application evidence](RESUME_EVIDENCE.md) · [Execution instructions](REPRODUCE.md)

## What changed

| Experiment | Matched baseline → candidate | Absolute and relative change | Classification |
|---|---|---|---|
| Spread discovery | KO/PEP → dynamic pairs, zero funded trades each | 0 trades, percentage undefined | No demonstrated improvement |
| PCA after additional exposure controls | Net CAGR −0.591% → −0.884% | −0.294 percentage points, loss magnitude up 49.7% | Rejected |
| HMM decision frequency | Daily → 21 sessions, turnover 25.99× → 8.06× | −17.93× or −69.0%, Sharpe +0.732 across zero | Promising but statistically inconclusive |
| Regime allocation at 5% volatility target | Static → HMM, Sharpe 0.626 → 0.571 | −0.054 or −8.7% | No demonstrated improvement |
| Synthetic hedge costs | Fixed threshold → cost-sensitive partial hedge, $1,516.93 → $1,317.47 | −$199.46 or −13.15% | Improved with supporting evidence for simulated costs |
| 95% joint tail score | Gaussian → filtered history, −3.579 → −3.854 | −0.275, 7.7% of absolute baseline score. Score ratios depend on units | Improved with supporting evidence on inspected dates |
| 99% VaR breaches | Gaussian → filtered history, 38 → 17 | −21 or −55.3%, closer to 15.08 expected | Promising but statistically inconclusive for joint loss |
| Allocation | Equal → no-view Black–Litterman, Sharpe 1.4763 → 1.4814 | +0.0051 or +0.35% | No demonstrated improvement |
| BTC one-hour MAE | Price Ridge → extended sentiment, $214.50 → $218.16 | +$3.66 or +1.71% | No demonstrated improvement |
| Timely NLP and executable short universe | No contemporaneous sample | No estimable effect | Blocked by unavailable data |
| Prospective candidates | Zero observed sessions | No estimable effect | Awaiting prospective validation |

## Common design and limits

The [frozen original](baseline-manifest.json) identifies 177 files at a dirty working snapshot based on commit `58cf784`. Original US strategy and Gaussian risk/derivative results replayed exactly. Original BTC replay matched 42,460 saved predictions with its own dependency versions. The [audit](AUDIT.md) separates signal, validation, data and execution weaknesses. The result inventory includes the rejected PCA implementation and failed EVT run. It records individual fits, evaluation rows, forecasts, simulation paths and diagnostic splits. These different records are **not** independent strategy trials. Earlier research outside the frozen repositories has unknown search breadth.

US studies use the privately retained Yahoo adjusted-close panel identified by [SHA-256](../validation/protocol.json). Revised prices, present-day survivors and static peer groups limit inference. The alternate panel is another inspected survivor sample. Dated membership, delistings, actual borrow availability, depth and effective spreads remain unavailable. The execution filter rejects absent, late or invalid records and supports ADV participation, fee and borrow limits. No executable eligibility is inferred from price completeness.

Equities use 1,255 sessions from 4 January 2021 through 31 December 2025, $100,000 initial cash, decision-close signals, next-close whole-share fills, cash and collateral checks, a 1× gross ceiling and no cash interest. The one-way grid is 0, 2, 5, 10 and 20 bp, split 40% commissions and 60% slippage. The 3% annual short fee and 150% collateral are inherited research assumptions for comparability. They are not historical stock-loan quotes. Results at 5 bp are the primary comparison. Returns use 252-session annualization, zero reference rate, sample SD, compounded wealth and running peak drawdown. The execution models rerun holdings at each cost. Reported break-evens interpolate adjacent sign changes in CAGR and never extrapolate. [Cost grid, factor exposures, years and inference](results/diagnostics-v1/results.json)

Paired daily means use 1,999 circular bootstrap replications, seed 1729 and 20-session blocks, or 24 hours for BTC. Intervals are marginal 95% unless stated. The HMM cadence comparison uses 99.5%. Fourteen one-day joint-score contrasts use 1 − 0.05/14 confidence. Extreme bootstrap endpoints depend on few resamples. Bartlett HAC uses lag 20, with dependent Benjamini–Yekutieli adjustment for nondegenerate equity contrasts. Intervals condition on fitted rules, historical screening and available dates. No historical period is fresh confirmation. The descriptive regression uses SPY and six peer returns minus SPY, including overlapping holdings. Its intercept is not causal alpha. Effective-session estimates cap sample variance divided by HAC mean variance at the observed count. They do not count independent bets. The [deflated Sharpe implementation](../../apps/engine/qresearch/research_validation.py) declines an IID probability without an explicit assumption. Unknown prior trial dependence and persistent holdings preclude a defensible headline DSR.

## 1 · Spread discovery

**Hypothesis.** Formation-only economic screens might find repeatable mean reversion outside KO/PEP. [Runner](run_spreads.py) · [Formation trials](results/spreads-v3/trials.json) · [Fold outcomes](results/spreads-v3/results.json) · [Trading episodes](results/diagnostics-v1/activity.json) · [Figure](figures/spread-diagnostics.png)

Six four-stock groups yield 36 within-group pairs. Each outer fold uses 378 initial sessions and 126 inner validation sessions. Thresholds 1.5, 2 and 2.5 compete by inner net Sharpe with a 0.5 exit. Undefined scores cannot win. Refit eligible rules on 504 sessions before up to 126 later sessions. Fixed KO/PEP retains entry 2. Each fold liquidates and resets capital. Ten folds generated 130 inner evaluations and 250 family/fold/cost outcomes per version.

For log spread s = log(P)w, fit s(t+1) = a + φs(t) + ε. Half-life is −log(2)/log(φ) only for 0 < φ < 1. The screen requires 2–60 sessions, half-sample variance ratio 0.25–4, mean shift ≤1 SD and dependent FDR q ≤0.05. Residual ADF, Hurst and maximum centered cumulative deviations are diagnostics. The latter mark potential breaks without assuming IID critical values. Rolling OLS and Kalman innovations use prior coefficients. The Kalman arm inherits the same formation gate. Inverse spread volatility limits sizing, with one pair per group and a formation dispersion floor for 5 bp round trips.

KO/PEP failed all ten full formations. Of 360 unique inner pair tests, 23 passed nominally (6.4%), 218 met stability conditions, and zero cleared the joint rule. Three of 60 nominal Johansen screens passed (5%), without basket-wide multiplicity control. No fixed, dynamic, Kalman or basket arm funded an outer trade. Their return is zero and Sharpe, Sortino and per-trade profit are undefined. All four show **no demonstrated improvement**.

PCA projects standardized returns off the first training component and converts loadings back to return units. [v1 was rejected](results/spreads-v1/review.json), v2 corrected the scaling and v3 saved full ledgers. At 5 bp the separate PCA family recorded 653 accepted rebalances, 12,311 filled legs and 97 flat-to-flat portfolio episodes. Episodes averaged 5.73 holding sessions and −$26.22 net including borrow. Legs are not standalone trades. Sharpe −0.090, Sortino −0.129, drawdown −11.42%, turnover 64.57×, SPY coefficient 0.014. The paired daily interval versus cash was [−1.94, 1.44] bp. CAGR at the five costs was +2.67%, +1.36%, −0.59%, −3.73% and −9.77%. Break-even was about 4.09 bp.

[Additional neutralization](results/exposures-v1/results.json) retained the original inner choices and projected targets off sector dummies, training SPY beta and PC1 with a 15% name cap. Turnover fell to 46.99× and drawdown to −6.95%, but Sharpe fell to −0.363. The paired mean interval was [−1.45, 1.20] bp. Both PCA variants are rejected for trading. Whole-share rounding and drift can reintroduce exposures.

## 2 · Regime allocation

**Hypothesis.** Less retargeting could preserve information while reducing turnover. [Cadence study](results/regime-v1/results.json) · [Independent sleeves](results/controls-v1/results.json) · [Per-fit parameters](results/controls-v1/fits.json) · [State timeline](figures/regime-timeline.png) · [Equity and rolling Sharpe](figures/regime-equity-drawdown.png) · [Cost attribution](figures/regime-cost-turnover.png)

KO, XOM, JPM, MSFT, JNJ and WMT form the common panel. The three states preserve the original trend, range and high-volatility budget hypotheses. Each expanding refit after 504 initial observations and then every 126 sessions standardizes training data only. Filter p(t) ∝ emission(x(t)) × [p(t−1)T] and mix budgets by p(t). No backward decoding. Fit logs retain small likelihood decreases. State names reflect relative fitted moments. Entropy divided by log(3) summarizes uncertainty. The hysteresis rule switches only for a posterior lead above 0.25. No search over state counts was justified by these three specified budgets.

| Decision rule at 5 bp | HMM Sharpe | Static Sharpe | HMM CAGR | Annual turnover |
|---|---:|---:|---:|---:|
| Daily | −0.140 | −0.500 | −0.85% | 25.99× |
| Every 5 sessions | 0.120 | −0.374 | 0.47% | 17.65× |
| Smoothed 5-session, 0.2 update and 0.05 band | 0.220 | −0.261 | 0.75% | 9.94× |
| Diagonal covariance, 5 sessions | 0.320 | −0.374 | 1.46% | 17.26× |
| Every 21 sessions | 0.592 | 0.516 | 3.03% | 8.06× |

The 21-session change raised CAGR 3.88 points and reduced maximum drawdown from 11.99% to 6.87%. Annual execution drag fell from 1.30% to 0.40%, borrow stayed near 0.77%. At zero execution cost CAGR still changed from 0.47% to 3.39%. Different holding paths account for much of the difference. Daily break-even was approximately 1.75 bp. The 21-session HMM stayed positive through 20 bp (1.80%). The paired daily change interval [−1.14, 4.23] bp includes zero. Matched static at 21 sessions trailed by only 0.077 Sharpe and the paired return interval [−0.67, 1.32] bp includes zero.

For a common 5% annual target, use trailing 126-session volatility of each proposed net basket, subject to 80% gross. Realized HMM/static volatilities were 4.93%/4.66%. The paired daily interval [−1.25, 1.11] bp and reversed Sharpe ordering argue against incremental regime value. Hysteresis scored 0.563 before targeting and 0.542 after. Slower schedules are promising but statistically inconclusive. Hysteresis shows no demonstrated improvement.

Standalone 21-session Sharpes were 0.231 for moving-average momentum, 0.422 for mean reversion, 0.082 for the six-asset statistical arbitrage sleeve, −0.344 for cross-sectional momentum, −0.229 for breakout, −0.820 for sector rotation and −1.343 for the low-volatility factor. The last four are rejected as standalone candidates here. The first three do not establish independent alpha. Buy-and-hold SPY with 2% cash headroom scored 0.887. Simple long-only trend and volatility gates scored 1.434 and 1.257, with different directional exposure. Inverse volatility and risk parity scored 1.367 and 1.364 on the 90% long-only allocation panel below. These are benchmarks, not matched risk claims.

The [combined optimizer](run_controls.py) maps nonnegative sleeve budgets to positions w. It maximizes 0.25 times the trailing mean contribution less 3w′Σw, a 5 bp L1 trading penalty amortized over 21 days and a quadratic turnover penalty. Ledoit–Wolf covariance penalizes correlated exposures. Caps are 35% per sleeve, 25% per name and represented group, 45% absolute net and 80% gross. Prior targets approximate current exposures. Net Sharpe −0.238 rejects this combination. All short strategies remain blocked for external use.

## 3 · Options and hedging

**Hypothesis.** Partial adjustment can reduce unnecessary stock trading for similar inventory risk. [Six-policy simulation](results/hedging-v1/results.json) · [Stress comparisons](results/stress-v1/results.json) · [Frontier](figures/hedge-cost-risk.png) · [Pricing check](results/pricing-v1/results.json)

The original 64 synthetic paths remain separate. Unhedged/hedged delta RMSE was 482.57/219.99 shares, mean marked P&L −$1,457.69/−$2,836.30 and hedge cost $1,525.94. The matched upgrade uses 64 development, 64 validation and 256 reserved seeds, six policies and five scenarios, or 11,520 policy paths. GBM, stochastic volatility, jumps, doubled realized volatility and thin liquidity share shocks within each comparison. Quotes use inventory skew and prior events. The account enforces contract, cash and collateral constraints. Only the stock and quoted option are available, so a second independent gamma hedge cannot be demonstrated.

For stock adjustment u and net delta D, minimize λ(Sσ)²Δt(D+u)² + cS|u|. The partial hedge trades to the band edge with a 15-share floor and integer truncation. The floor and discrete fills make this a constrained heuristic. Adaptive thresholds use gamma, remaining maturity and volatility. Policy assessment also reports the equal mean of four ratios to the scenario fixed threshold for hedge cost, mean delta RMSE, P&L SD and RMS contracts. This dimensionless loss was defined after v1 and before 128 additional paired seeds. It is preference-dependent.

| Reserved GBM seeds | Delta RMSE | Stock cost | Marked P&L | After hypothetical liquidation |
|---|---:|---:|---:|---:|
| None | 478.96 | $0 | −$1,249.52 | −$1,260.88 |
| Every ten events | 398.43 | $396.42 | −$1,290.92 | −$1,307.00 |
| Fixed threshold | 217.38 | $1,516.93 | −$2,571.67 | −$2,587.93 |
| Adaptive | 217.42 | $1,527.63 | −$2,580.61 | −$2,596.90 |
| Cost band | 217.36 | $1,509.00 | −$2,555.40 | −$2,571.67 |
| Partial | 216.78 | $1,317.47 | −$2,361.78 | −$2,378.01 |

The partial policy's paired 95% normal cost interval was [−$203.15, −$195.76]. Delta changed −0.60 shares (−0.28%), interval [−1.21, 0.01]. Marked loss shrank $209.89, interval [$149.87, $269.90]. P&L SD fell from $1,682.74 to $1,640.61. The largest 256-path paired delta SE across all scenarios and policies was 5.23 shares, below the 10-share precision target. Prefix estimates at 64/128/256 are retained. The adaptive policy shows no demonstrated improvement. The cost band is inconclusive. Frequency and unhedged policies trade higher residual risk for lower cost. No policy has demonstrated positive market profitability.

The additional 1,024 paths varied hedge delay (one to three events), directional adverse selection (0.25 to 1) and slippage (1 to 5 bp). Composite losses were 0.985 reference, 0.999 slow, 0.969 adverse and 0.921 expensive. With 5 bp slippage partial hedging saved about $2,358 but increased delta RMSE by 14.55 shares. Under thin liquidity the excess was 8.23–12.50 shares by marginal interval. No universal dominance follows.

Analytic price and Greek checks include parity, finite differences and limiting cases. The retained C++ build under WSL and Python matched 5,000 shared inputs to within 2.3 × 10⁻¹³ absolute across outputs. For a one-year ATM call with spot 100, rate 5% and volatility 20%, the analytic value was 10.45058. Discounted payoff RMSE across 32 seeds fell from 0.487 to 0.145 to 0.054 at 1k, 10k and 100k paths. Synthetic cash omits lending, dividends and stock borrow. Liquidation uses a hypothetical external spread.

## 4 · Portfolio tail risk

**Hypothesis.** Updating conditional scales while retaining empirical joint innovations should improve tail scores without indiscriminately inflating forecasts. [One-day results](results/risk-v1/results.json) · [Five-session forecasts, EVT and stresses](results/risk-extensions-v2/results.json) · [Breach timeline](figures/risk-breach-timeline.png) · [Calibration](figures/risk-calibration.png)

MSFT, JPM, XOM, JNJ and PG start each forecast equally weighted. From 2 January 2020 through 31 December 2025 each rolling fit uses 252 preceding sessions and 10,000 simulated draws. Gaussian, multivariate Student-t with shared χ² scaling and five degrees of freedom, EWMA, shrinkage and GARCH use correlated shocks. Filtered history standardizes each vector using strictly preceding EWMA second moments with decay 0.94, resamples joint residual vectors and updates variance recursively. The historical and block variants preserve observed cross-sectional dependence. One-day blocking cannot capture serial ordering.

For loss L, forecast quantile q, ES e and exceedance probability a, minimize log(e) + [q + max(L−q,0)/a]/e − 1. The ES identification moment e − q − max(L−q,0)/a should average zero. Quantile loss, Kupiec coverage, Christoffersen independence, conditional coverage and transition counts are retained. Sparse tail transitions weaken asymptotic testing.

| Model | 95% breaches | 95% joint score | 99% breaches | 99% joint score |
|---|---:|---:|---:|---:|
| Gaussian | 75 | −3.579 | 38 | −2.537 |
| Historical | 69 | −3.667 | 21 | −3.033 |
| Student-t | 82 | −3.604 | 29 | −2.875 |
| EWMA | 93 | −3.807 | 41 | −3.172 |
| Filtered historical | 74 | −3.854 | 17 | −3.411 |
| Shrinkage | 77 | −3.565 | 39 | −2.451 |
| GARCH | 77 | −3.843 | 32 | −3.256 |
| Block | 69 | −3.675 | 21 | −3.037 |

At 95% the Gaussian breach-day realized loss versus ES was $2,461 versus $1,779 per $100,000. Filtered history recorded $2,341 versus $2,282 on its own breach dates. The sets differ. On identical dates the joint-score difference was −0.275 [−0.824, −0.022] and quantile loss fell from 0.001416 to 0.001220 (13.8%). Conditional coverage p changed from 0.047 to 0.478. At 99% breach rates fell from 2.52% to 1.13%, but the adjusted score interval [−2.918, 0.0011] includes zero. Mean ES identification residual improved from −0.02790 to −0.00301, with respective marginal intervals [−0.0681, −0.0029] and [−0.0110, 0.0028]. Failing to reject is not proof of calibration.

GARCH improved 95% joint scoring [−0.798, −0.049] but failed 99% conditional coverage (p ≈ 0.00007). Historical, block, EWMA, Student and shrinkage show no consistent improvement across both coverage and scoring. On 301 nonoverlapping five-session outcomes, Gaussian and filtered history each had 16 breaches at 95%, and 9 versus 3 at 99%. Five-day evidence remains inconclusive. EVT requires 50 excesses, so 252 observations are insufficient. At 1,000 observations the generalized Pareto fit had 14 breaches at 99% but rejected conditional coverage (p ≈ 0.00073). Reject it for deployment. The [failed threshold run](results/risk-extensions-v1/review.json) remains recorded.

The stress file contains Gaussian Euler component and marginal allocations, concentration, volatility and correlation shocks. Those derivatives apply to simple-return analytical risk. Historical daily-reset replay returned −32.91% in the specified 2020 crisis, +5.95% in the specified 2022 interval and −3.64% in April 2025. [Path convergence](results/risk-extensions-v2/convergence.csv) spans three origins, three seeds and 5k/10k/20k draws. These are forecast evaluations without trades. Depth-based liquidation losses remain blocked.

## 5 · Allocation and estimation error

**Hypothesis.** Regularization and hierarchical diversification should outperform noisy sample optimization after costs. [Methods](../../apps/engine/qresearch/portfolio_research.py) · [Full results including ES](results/portfolio-v1/results.json) · [Window sensitivity](figures/portfolio-window-stability.png) · [Rank checks](results/exposures-v1/results.json)

Use the same six stocks, long-only weights summing to one within a 90% risky budget, a 45% relative name cap and decisions every 21 sessions. There were 1,800 successful fits across three windows and 150 cost/window/policy evaluations. The minimum-variance objective is w′Σw, diversification maximizes w′σ/√(w′Σw), and CVaR minimizes the 95% empirical tail epigraph. Mean-variance minimizes 2w′Σw − μ′w plus 5 bp times target turnover divided by 21. Robust adds √(w′Σw/n). The no-view Black–Litterman control uses equilibrium returns 4Σw(equal). The cost sweep varies realized costs with the fitted penalty fixed. Prior target drift approximates holdings.

| Net Sharpe at 5 bp | 126 | 252 | 504 |
|---|---:|---:|---:|
| Equal | 1.476 | 1.476 | 1.476 |
| Inverse volatility | 1.361 | 1.367 | 1.392 |
| Minimum variance | 1.082 | 0.937 | 0.924 |
| Mean variance | 1.040 | 1.316 | 1.062 |
| Maximum diversification | 1.362 | 1.315 | 1.307 |
| Risk parity | 1.368 | 1.364 | 1.369 |
| Hierarchical risk parity | 1.279 | 1.190 | 1.214 |
| Black–Litterman | 1.478 | 1.481 | 1.466 |
| CVaR | 1.161 | 0.644 | 0.823 |
| Robust | 0.955 | 1.324 | 1.058 |

At 252 sessions the no-view prior raised CAGR from 17.88% to 18.30% but increased volatility from 11.60% to 11.82% and drawdown from 11.35% to 12.48%. Paired daily interval [−0.36, 0.59] bp. Mean weight HHI rose from 0.1667 to 0.1698 and mean absolute target movement from 0 to 0.0360. No alternative consistently improves on equal weighting.

[Estimation diagnostics](results/diagnostics-v1/trials.json) compare training means and covariances to subsequent held returns, excluding the next-close fill interval. Ledoit–Wolf improved minimum-variance Sharpe over sample covariance from 0.870 to 0.937 and from 0.853 to 0.926 on the alternate PEP/CVX/BAC/IBM/MRK/COST panel. Mean-variance with shrinkage scored 1.293 versus 1.198 equal on the alternate panel, reversing the original ordering. EWMA did not dominate. Six assets and at least 126 observations provide little justification for high-dimensional spectral cleaning. No fundamental factor data were available. Peer and beta controls were evaluated separately.

For the ten synchronized 252-session policy paths at 5 bp, the in-split Sharpe winner ranked in the lower half of the complement on 98 of 252 symmetric five-of-ten block splits (38.9%). This PBO diagnostic measures ranking instability of already-generated paths. Splits overlap and use both time directions. They never feed forecasts or selection. No such probability is reported for zero-trade spreads, overlapping forecast losses or unmatched simulations.

## 6 · BTC forecasting

**Hypothesis.** Timely text might improve hourly price and distribution forecasts after conditioning on market features. [Timing and folds](results/sentiment-v1/protocol.json) · [Five targets](results/sentiment-v1/results.json) · [Additional baselines](results/forecast-controls-v1/results.json) · [Calibration bins](results/forecast-controls-v1/calibration.json) · [Figure](figures/sentiment-forecast-comparison.png)

The secondary project's recent sample has 4,320 hourly bars, 401 scored posts and about 8.6% coverage. All 414 raw observations arrived too late for the backtest. Publication-time aggregates are an optimistic retrospective experiment. [Prospective preprocessing](../../apps/engine/qresearch/sentiment_research.py) filters duplicates and quality flags, requires real availability, preserves missingness and computes confidence-weighted decay, dispersion, acceleration, surprise and abnormal sampled activity. Engagement counts do not establish historical availability. Funding, open interest and order flow lacked matched timestamped records. No feed was purchased.

Five rolling evaluations and one previously inspected final segment use identical origins across arms, with training labels ending before the first evaluation decision. The final 721 origins span 18 October 2026 07:00 through 17 November 2026 07:00 UTC. Hourly coverage moved from 8.53% training to 8.74% evaluation, observed mean sentiment from −0.007 to +0.036. A training-only imputer with indicators and scaler precedes Ridge and logistic regression. Predict cumulative log return, sign probability, realized sum of squared hourly returns, absolute return and empirical residual 10th/90th quantiles. Quantile intervals are unconditional residual approximations. The zero-return price forecast is the random walk and its volatility control uses trailing 24-hour mean squared returns. ARIMA(1,0,0) on hourly returns uses conditional least squares and iterated forecasts. Shallow boosting tests nonlinearity without a model search.

| Final price MAE in USD | 1h | 2h | 3h | 4h | 5h |
|---|---:|---:|---:|---:|---:|
| Random walk | 215.32 | 307.38 | 379.26 | 446.62 | 508.11 |
| Historical mean | 215.39 | 307.56 | 379.56 | 447.20 | 508.85 |
| ARIMA | 214.99 | 307.59 | 379.32 | 446.88 | 508.27 |
| Price Ridge | 214.50 | 307.21 | 379.86 | 446.23 | 507.58 |
| Original text | 218.15 | 315.30 | 389.39 | 459.92 | 524.14 |
| Extended text | 218.16 | 314.38 | 388.44 | 459.99 | 522.91 |
| Price trees | 217.56 | 310.94 | 382.90 | 454.24 | 515.85 |
| Text trees | 219.48 | 310.86 | 384.28 | 458.58 | 523.39 |

One-hour extended text increased MAE by $3.66 [+$0.33, +$7.16] before multiplicity adjustment. RMSE rose from $332.63 to $334.41. Return R² against zero fell from −0.0014 to −0.0124 and Brier loss rose from 0.2498 to 0.2551. Central 80% interval coverage was 77.25%. The tiny two-hour tree benefit did not repeat across horizons. No model establishes incremental text value. Reject retrospective NLP for trading. Cost-adjusted execution would rely on unavailable first-seen data. A prospective test requires a new timestamped sample.

## 7 · Prospective safeguards and decision

[Registration](prospective/registration.json) · [Independent event review](../../apps/engine/paper/research_review.py) · [Review tests](../../apps/engine/tests/test_research_paper_review.py)

The isolated paper store contains one inactive equal-weight control draft. Its config and event-chain hashes replayed unchanged. The 21-session HMM remains a research candidate pending short-capable adapter parity and dated borrow. Filtered historical risk is a shadow forecast candidate pending a timestamped feed. Existing paper infrastructure handles order simulation, risk limits, cash, positions, costs, durable events and recovery. The reviewer verifies chained events and input hashes and counts declared session closes. Configured prospective next-open fills would differ from historical next-close proxies. No broker-connected workflow or live order was enabled. Reviews at 30, 60 and 90 trading sessions correctly contain zero observations and null performance.

**Highest-value next experiment.** Freeze the Gaussian and filtered models on the five-stock risk book, log both forecasts with timestamped inputs before each new outcome and track paired 95% joint loss as the single primary endpoint. Use 99% coverage and clustering as secondary diagnostics. Use 30/60/90 sessions for operational checks only. Ninety sessions imply fewer than one expected 99% breach. Set a fixed longer evaluation horizon and power analysis before collection. No interim model changes or early superiority claims. A separate user decision is required before any external connection.

## Method references

The methods adapt [Engle and Granger on cointegration](https://users.ssc.wisc.edu/~behansen/718/EngleGranger1987.pdf), [Benjamini and Yekutieli on dependent discovery](https://www.math.tau.ac.il/~ybenja/MyPapers/benjamini_yekutieli_ANNSTAT2001.pdf), [Ledoit and Wolf on covariance shrinkage](https://perso.ens-lyon.fr/patrick.flandrin/LedoitWolf_JMA2004.pdf), [Whalley and Wilmott on hedging costs](https://users.ox.ac.uk/~ofrcinfo/file_links/mf_papers/1999mf09.pdf), [Patton, Ziegel and Chen on joint tail models](https://public.econ.duke.edu/~ap172/Patton_Ziegel_Chen_ES_dec18.pdf) and [Bailey and López de Prado on deflated Sharpe](https://davidhbailey.com/dhbpapers/deflated-sharpe.pdf). These motivate methods. All numerical claims here derive from local experiment outputs.

## 8 · Final sensitivity and verification

A [second interval calculation](results/score-sensitivity-v1/results.json) kept the original daily scores fixed and increased bootstrap precision to 50,000 draws. For filtered history minus Gaussian at 95%, adjusted intervals for 10, 20 and 40 sessions were [−0.723, −0.041], [−0.810, −0.028] and [−0.841, −0.021]. At 99% they were [−2.549, −0.040], [−2.892, −0.0024] and [−3.042, 0.0081]. The sign at the upper endpoint is sensitive to block length and simulation precision. The original interval remains visible. The 99% classification remains inconclusive. Across the three convergence dates the average cross-seed SD of Gaussian 99% ES fell from 0.000787 at 5k draws to 0.000352 at 10k and 0.000130 at 20k. Only three seeds per date were used.

The [frozen paper specifications](prospective/specifications-v1.json) identify exact source and protocol hashes for the inactive HMM/static and filtered/Gaussian pairs. [Verification record](WORK_PLAN.md) covers the engine, browser and independent computations. [Reproduction instructions](REPRODUCE.md) map each study to its runner and distinguish private inputs from derived outputs.
