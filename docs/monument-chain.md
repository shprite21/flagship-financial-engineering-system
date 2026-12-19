# Monument — Powered by FES

Monument opens a read-only NIFTY 50 option chain at [/monument](http://127.0.0.1:5273/monument). The grid is a **synthetic replay**. The two expiries, contract terms, levels, rates, dividend yield, clocks, sizes and activity are fictional. **NSE reports** opens a separate historical coverage audit. Those files never supply intraday quotes to the grid. No order or activation path exists here.

## Start and inspect

From the repository root, use Node 24 and Python 3.12. Run `./setup-flagship.ps1 -Python python` to update the engine environment, including the pinned DuckDB dependency. For a new web checkout run `npm run install:ci` inside `apps/web`. Start `./start-flagship.ps1` and open the link above or choose **Monument** in Research. **FES Research** opens the companion in a separate browser tab. The backend lifetime still follows the development launcher. The Windows installer and independent WebView2 application are open work.

1. Choose the weekly or monthly fixture and 7, 11 or 21 strikes. The full loaded expiry always contains 21 strike pairs. The view centers on the strike nearest to spot, choosing the lower strike on a tie. ITM and OTM use the exact spot, so the nearest strike may also be ITM.
2. Select a call on the left or a put on the right. **Market** shows quote sides and activity. **Greeks** switches to mid-IV sensitivities. Narrow screens keep key columns visible and move the full book and terms to the inspector. Keyboard users can tab to each leg and press Enter. The top banner always identifies synthetic replay with execution disabled.
3. In the bottom scenario selector switch to **Stale call**, **Missing call** or **Crossed book**. Inspect the affected 25,000 call. **Restore quotes** creates or reopens the later version. The 3-second limit is a fixture policy applied at the simulated cutoff. Waiting in real time does not change a frozen observation.
4. Choose **Show saved observations**. Each linked cutoff opens a complete snapshot. Only versions already captured in this profile, with matching calculation source, expiry, provider, rights and instrument terms, through that cutoff are eligible. The query covers up to 60 recent matching snapshots. An absent quote remains a gap. Open interest change uses the supplied reference, not the preceding row.
5. The history selector retains up to 20 local browser references. A bookmark with `?snapshot=<64 hex digits>` works in the same backend profile. Use **Export snapshot** to keep a canonical JSON package containing typed inputs, computation and dependency digests, the exact result and snapshot ID. Browser storage contains IDs and display labels only for this view.
6. If loading fails, retry the same selection after checking the gateway. A missing ID can be recovered by returning to the fresh fixture. Evidence remains in the original profile. History verification fails closed on a corrupt partition. The independent full snapshot is still readable if its own digest verifies.

## Market breadth

Open **Market breadth** in the option chain toolbar after loading fresh quotes. A blocked chain must be restored first. The two cases share the snapshot’s ending spot and UTC cutoff. Both begin at ending spot divided by 1.005. This is a separate, five-minute thought experiment. All member identities, sectors, weights and trades are fictional. It cannot explain a real NIFTY move or fill gaps in the signal panel.

1. Compare **Broad move** with **Concentrated move**. The synthetic price index gains 50 basis points in each. In the first case 42 members advance and the average member gains about 0.44%. In the second only eight advance and the average member loses about 0.11%. The top eight names have 49.6% of the starting weight. Their share of absolute contributions changes from about 51% to 78%.
2. Choose **Return** or **Contribution**. Select a numbered member with the mouse or keyboard. The inspector shows the member’s start and end prices, float shares, quantity-weighted trade price, mean close, volumes and cash per share. **Inspect 20 trade records** shows individual events and when each arrived. Rows above the divider cover the preceding five minutes.
3. Choose **Delay SIM-01 close**. The largest member’s last trade now arrives two seconds after the cutoff. Its 10% weight stays in the denominator. The close and contribution become unavailable, and the remaining 49 members explain only part of the index move. Sector and overall estimates that require all members become unavailable. Expand **Sector statistics, minute history and method** and compare the first four minutes across exports. They remain identical.
4. Reload in the same profile to reopen the saved pair by ID. The display starts on the broad case and the return view. Clear the delay to recover the original study ID. **Retry breadth** repeats a failed request. **Rebuild from snapshot** requests a complete pair using the active chain. Close with Escape to return to that chain.

### Calculation and scope

The effective membership, sector and float must be known by the start and remain valid through the cutoff. The starting market value is the opening price times float shares. Divide by the full opening market value to get weight. Each contribution is the initial weight times the simple price return. Sector impact sums these contributions. The residual is the index return less all observed contributions, including the effect of any missing weight. The sector return divides sector impact by the original sector weight only for complete coverage. There are no in-window rebalances. The synthetic ₹0.50 distribution on SIM-04 contributes 0.0065% to the separate cash yield and is excluded from the price index.

Net breadth is advances minus declines divided by member count. Weighted net sums each member’s return sign times its weight within the group. Unchanged members contribute zero. When the net count and index return have the same sign the display says breadth confirms the move. Opposite signs indicate divergence. A tie gives a mixed reading. The advance/decline ratio is unavailable without a decline. Dispersion is the population standard deviation across members using equal or initial value weights. Concentration is the sum of squared opening weights. The top eight gross share divides their absolute contributions by the sum of all absolute contributions and is unavailable at zero gross.

Each member has two simulated trade prints per minute. VWAP equals total traded value divided by total shares in the current window. Relative volume divides current by preceding five-minute volume. Its group statistic is the unweighted mean across members. The moving average uses the five final prints of each minute, one per minute. A high or low requires a final price strictly outside the preceding five-minute trade range. All comparisons use unrounded numbers. Each history point requires every expected print received by that minute. No carried prices, rescaled missing weights or inferred trades.

### Replay the paired study

Choose **Export both cases** with and without the delay. Each export includes the original synthetic snapshot. From `apps/engine` run `& ./.venv/Scripts/python.exe -B -m monument.participation $file` with either absolute download path. The verifier requires matching sources and checks canonical bytes after recomputing both panels. Add `--breadth $file` to the [offline package command](#offline-replay-package) with the corresponding snapshot. After the development and production browser runs, use `& $py -B research/validation/audit_monument_breadth.py $developmentProfile $builtProfile` at the repository root. This separate NumPy calculation reads the individual trade records and verifies coverage, clocks, weights, sector reconciliation, the paired perturbation and time series with absolute numeric tolerance 10⁻⁹.

## Correlation lab

On a complete synthetic chain, open **Correlation lab** in the desktop toolbar. The selected weekly or monthly expiry sets the initial term. The experiment reuses the snapshot’s UTC cutoff, terminal spot and rate. It generates a separate set of hypothetical forward-ATM calls on the index and the 50 fictional [breadth](#market-breadth) members. It does not infer exchange quotes from the chain, estimate a model-free variance strip or authorize trading.

1. Select **Weekly**, **12 days** or **Monthly**. Compare implied correlation with the realized correlations of the same pairs, using the same weights. Click a chart minute or use the UTC selector. Choose a stock tile for its weight and bid, mid and ask IVs. Each sector row shows the cap-weighted mean IV and weighted standard deviations of annual IV, 20-minute price returns and one-minute sample volatility.
2. Change **Broad move** to **Concentrated move**. The index still gains 0.5% over the last five minutes. The two cases have the same simulated IV inputs at the final cutoff and different return histories. A change in the spread need not originate in the options.
3. Under **Pair matrix**, inspect a cell or select a row and column. Expand the row for all 50 values. Sample correlation is singular with only 20 returns. Switch to **25% shrinkage** and compare the rank, eigenvalue and pair correlations. This is a fixed sensitivity exercise with no fitted shrinkage intensity.
4. Choose **Stale SIM-01 call**, **Late SIM-01 close** or **Excess index IV**. Return to the preceding minute to compare the original window. A stale call leaves the realized matrix available. A missing close also removes the matrix. Both leave 49 eligible names and 90% of weight for the final implied calculation, so no basket estimate is displayed. An excessive index IV preserves the raw result and diagnostics. **Complete** restores the original quote scenario.
5. Open **Equal-stock simulator** and run a case. Use 1–200 stocks, 0–100% annual volatility in whole percentage points and a common correlation with up to four decimal places. The exact negative bound has a separate control. The plot and export reflect the last applied values.

### Correlation calculation

Fictional weights are opening price times free float shares divided by total opening float capitalization. Membership and floats must already be known throughout the lookback. Weights are fixed from the beginning of the five-minute demonstration. A deterministic prehistory around nominal prices precedes the ten minutes of synthetic trade records. The second print in each minute supplies that minute’s mark. The earlier observations never use subsequent returns. The experiment uses 26 consecutive UTC marks for six overlapping windows of 20 simple returns in one fictional session. Prices must be positive, received by the minute end and at most three seconds old.

Let Σ be the sample covariance with divisor 19. Shrinkage replaces it by 0.75Σ + 0.25 diag(Σ). For the unshrunk calculation, wᵀΣw must also equal sample variance of the 20 one-minute fixed-weight portfolio returns. This convention differs from a buy-and-hold index over the entire lookback. Realized quantities are per minute. The 20-minute dispersion uses endpoint price returns. Sector statistics normalize only within a fully eligible sector. No full-index estimate uses redistributed missing weight.

For each quote the forward is S exp(rT), with zero dividend yield and ACT/365F time measured at the observation cutoff. Strike equals forward. Require a positive uncrossed bid and ask, positive displayed size, spread at most 10% of mid, event no later than receipt, receipt by cutoff and age at most three seconds. For each price C, solve σ = 2Φ⁻¹((1+C/S)/2)/√T. At 12 days interpolate σ²T linearly between the two expiries, then divide by target maturity and take the square root. Reject missing brackets or decreasing total variance. The quote age range includes rejected quotes.

For exposures xᵢ = wᵢ σᵢ, diagonal variance D = Σ xᵢ² and pair denominator B = 2 Σ_{i<j} xᵢ xⱼ over distinct unordered pairs. The displayed proxy is (σ² index − D)/B. For the comparison, average realized pair correlations with weights 2 xᵢ xⱼ / B using those same IV exposures. The separate historical average uses sample standard deviations. A denominator ≤10⁻¹⁴ for IV or ≤10⁻¹⁶ for historical risk suppresses the estimate. A member sample variance ≤10⁻¹⁶ prevents correlation estimation. A correlation matrix eigenvalue below −10⁻¹⁰ fails the PSD check. Rank counts eigenvalues above 10⁻¹⁰.

The index volatility must fit between max(0, 2 max xᵢ − Σ xᵢ) and Σ xᵢ. The common-correlation interpretation additionally requires −1/(N−1) ≤ ρ ≤ 1 for N > 1. A failure retains the diagnostic and withholds the estimate and spread. The equal-weight recalculation holds index IV fixed. Opposite bid and ask scenarios assess price sensitivity without assigning probabilities or claiming attainable fills.

For equal exposures σ/N, summing N diagonal and N(N−1) off-diagonal entries gives σ index = σ √((1 + (N−1)ρ)/N). Before running the simulator, predict the effects of changing correlation to 0 and 1. With 50 stocks at 25%, these give 3.5355% and 25%. At 0.40 the result is 16.0468%. The exact singular lower bound gives zero. One stock retains its own volatility with no correlation parameter.

### Replay a correlation study

Use **Export study**. From `apps/engine`, run `& ./.venv/Scripts/python.exe -B -m monument.correlation $file` with the absolute download path. The verifier checks canonical bytes and rebuilds the evidence, including each input window, from the recorded selection and synthetic snapshot with matching Python, NumPy and source versions. A bookmark with `snapshot` and `correlation` IDs reopens the stored study in the same profile. If evidence is missing, retry or rebuild the default selection from the snapshot. Preserve exported inputs for other profiles.

Add `--correlation $file` to the [offline replay command](#offline-replay-package) with its matching snapshot. After running the development and built browser checks, run `& $py -B research/validation/audit_monument_correlation.py $developmentProfile $builtProfile` from the repository root. This independent reader solves discounted call prices by root finding and checks the matrices, interpolated IVs, coverage, stresses and simulator against the exported inputs. The forward IV proxy and the trailing return window have different horizons. No claim of predictive skill follows from this comparison.

## Direction study

From the chain toolbar choose **Direction study**. The desktop opens the reserved test for a rolling regression with complete stock derivatives. The study asks whether adding futures, options, breadth and a range regime improves next-close probabilities over a spot-only model. Use **Benchmarks** to compare simple predictions. Use **Omissions** to remove one input group from M5. The active chain supplies no study inputs. This is a separate, deterministic simulation with execution disabled.

1. Select a model. The chart traces down, flat and up probabilities. Select a target by clicking the chart or using the slider with arrow keys, Home or End. The forecast was issued at the previous close. The displayed outcome belongs to the selected target close.
2. Expand **Inputs and contributions**. Training means and population scales use eligible training rows. The intercept and signed terms sum to the log of the predicted up probability divided by the down probability. The strongest training correlation identifies a potentially redundant pair.
3. Choose **Delay SIM-01** and **First gap** on M6. Missing stock futures every thirteenth session and missing stock options every eighth reduce the common sample. Rows which require either absent input show a gap. Other models retain their own eligible predictions. Compare the all-model dates with the eligible column before interpreting an apparent improvement.
4. Use **First option** and expand **Calibration, hypothetical options and cost stress**. Compare the selected model’s three probability bins with observed up frequencies and counts. The option table shows both sides for the selected date. The summary includes only the side selected by the fixed probability rule on dates shared by all models.

### Direction inputs and tests

The [registered design](../apps/engine/monument/direction-protocol-v1.json) fixes seed 73483 and a [fictional panel](../apps/engine/data/direction_panel.py) with a common shock, stock-specific shocks and persistent volatility. No directional drift parameter is fitted to observations from a market. Index and member OHLC use the opening level and six subsequent intraday marks. Prices are in index or share points. Each synthetic basket resets daily to the same 50 weights, with no corporate actions or changes in membership. The panel is released together before 10:00 UTC. Stock derivative gaps represent unavailable inputs at that cutoff.

| Arm | Inputs added |
| --- | --- |
| M0 | Log open over previous close, log close over open, log high over low and five-session close log change |
| M1 | Index future divided by spot less one |
| M2 | Index total implied standard deviation and matched put over call open interest at one strike |
| M3 | Sign of each stock’s close return weighted separately by opening float weight and by share volume. Unchanged contributes zero |
| M4 | Float-weighted stock futures relative basis |
| M5 | Float-weighted stock implied standard deviation |
| M6 | Five-session change and weighted breadth each multiplied by the wide-range indicator. Wide requires a log range strictly above the median of the prior 20 ranges |

The index-plus-options arm combines M0 with M2’s extra inputs. M4 also serves as the M5 comparison without stock options. The futures are noisy same-maturity proxies. The call proxy assumes zero carry and a forward-ATM strike. For normalized premium `c`, total standard deviation is `2 Φ⁻¹((1+c)/2)`. There is no inference about option trade direction or dealer exposure. Open interest and volume are fictional counts.

[Estimation](../apps/engine/monument/direction_model.py) uses three symmetric logits. Minimize summed negative log likelihood plus half the sum of squared intercepts and four times the sum of squared slopes. Newton updates use backtracking. The first training origin is the 22nd close in the fit window. Below 60 pairs, an absent class, scale below 10⁻¹² or failed convergence withhold that fit. Benchmarks include always flat, training frequencies and five Gaussian controls. Mean and momentum shift the mean log return by the trailing 22- or five-session average. Both use the last 22 log returns’ root mean square. The remaining controls center at zero log change with the same RMS, EWMA or option-implied scale.

[Scoring](../apps/engine/monument/direction_scores.py) assigns simple close returns strictly below −20 bp to down and strictly above +20 bp to up. Both boundaries count as flat. This band is illustrative. Brier loss sums squared differences between the three probabilities and the observed class indicators. Lower is better. Paired differences subtract M0 on each model’s shared dates. The first and second halves use fixed blocks of 40 target dates, even when some forecasts are missing. Calibration bins use lower-inclusive thirds of the up probability and include 1 in the last bin.

**Option comparison.** Select the higher-probability direction only at 50% or higher and a margin of at least ten percentage points over the other direction. Otherwise abstain. Fix the synthetic cash-settled index strike at issue spot. At the following 03:45 UTC open, use the European model at opening spot and 80% of the prior implied total variance for the remaining 375 minutes. Add a 1% half spread, round the per-unit ask up to ₹0.05 and charge ₹20 per example. Double and triple both frictions. Require 50 units of depth and affordability under all three costs within an independent ₹100,000 budget. Every 17th target has only 25 units. Gross uses fair premium and expiry intrinsic value. Net subtracts the rounded ask and fee from intrinsic proceeds. Totals are integer paise, with half-up rounding. Abstentions and exclusions contribute zero. These sums compare hypothetical cases. They provide no account history, order fills or live fee estimates.

## Variance study

Open **Variance study** to compare 13 forecasts of next-session realized variance. The [design](../apps/engine/monument/variance-protocol-v1.json) uses seed 41972. Each [fictional session](../apps/engine/data/variance_sessions.py) includes an overnight move and 25 fifteen-minute intraday moves. The realized target sums all 26 squared log changes. The plot, bias and error magnitudes use variance × 10⁴. QLIKE uses unscaled variance and equals `log(forecast) + realized / forecast`. Lower is better. Use **First gap** on the joint model to inspect a withheld prediction. Expand the training record for fitted coefficients, GARCH persistence, residual error and input coverage.

[Models](../apps/engine/monument/session_variance.py) include last session, a 22-day mean, EWMA with decay 0.94, variance-targeted GARCH(1,1), HAR-RV using one-, five- and 22-session averages and next-close index implied variance. Compare HAR plus index IV with the additional dispersion and regime terms. High means current variance exceeds its prior 60-session median. The final five arms test implied correlation, its spread over a 20-session realized estimate using the same exposures, weighted member less index total standard deviation, their joint effect and an interpolated joint model. The last uses total variances at half and 1.5 times the target maturity. Pricing uses zero carry and normalized ATM calls. An unavailable SIM-01 option every eighth session in the delayed setting suppresses affected estimates. The index quote stays available.

[Paired losses](../apps/engine/monument/variance_scores.py) use EWMA as the reference for the first eight models and HAR plus index IV for the final five. Forecasts at or below 10⁻¹⁶ or above one, nonfinite estimates and failed fits are unavailable. A small positive forecast can incur a very large loss. In the rolling complete synthetic test on 27 October 2026, the interpolated joint estimate was about 4.92 × 10⁻⁸ against 3.09 × 10⁻⁵ realized. Its QLIKE of 611.76 remains in the comparison.

### Shared study clocks and reproduction

Both studies use 320 fictional weekdays from 1 September 2025 through 20 November 2026, without exchange holidays. The two seeds produce different scenarios. Outcomes do not overlap. Each local evidence registry records the protocol first. Predictions are saved before generating the next panel. After 160 initial sessions, targets 161–240 are validation and 241–320 are reserved. Refit every 20 issues using 160 rolling sessions or an expanding history. Only labels matured by issue can train the model. Later fits may use earlier matured outcomes. The fixed models receive no validation-based tuning.

Reported 95% intervals require at least 60 consecutive pairs with variation. HAC uses five Bartlett lags. Circular resampling uses 1,000 draws at each of five and ten sessions with seed 41973. The conservative Benjamini–Yekutieli bound uses p = 1 for all other contrasts in the prespecified family of 144 direction or 96 variance comparisons. Short samples and dependence limit interpretation. Neither study establishes prospective skill.

**Reopen and verify.** Reload a saved link in its original profile, or retry a failed load. **Run default study** regenerates the default case. Save **Export direction** or **Export forecasts** and use its absolute path below from `apps/engine`. The verifier rebuilds all issues and scores with the original registered source and package versions. A changed export, mismatched version or different experiment fails.

```powershell
& ./.venv/Scripts/python.exe -B -m monument.direction $direction
& ./.venv/Scripts/python.exe -B -m monument.variance $variance
```

Add `--direction $direction --variance $variance` to the [offline replay command](#offline-replay-package) as needed. The studies are independent of the required snapshot. After running the development and built desktop checks, use the two full profile paths at the repository root. The [direction audit](../research/validation/audit_monument_direction.py) refits with BFGS and checks probabilities, attribution, calibration, uncertainty, membership, clocks and option arithmetic. The [variance audit](../research/validation/audit_monument_variance.py) reconstructs the inputs, fits and losses. Each compares all four selections across six copies.

```powershell
& $py -B research/validation/audit_monument_direction.py $developmentProfile $builtProfile
& $py -B research/validation/audit_monument_variance.py $developmentProfile $builtProfile
```

## Linked chart replay

Select a contract in a complete synthetic expiry and choose **Replay charts**. For a blocked book, use **Restore quotes** first. The chart opens at minute 30 of a simulated hour. The original chain stays frozen at its own cutoff. No authenticated feed, historical intraday series or execution is involved.

1. Choose index spot or futures above a call or put on the same strike. Move the pointer over a chart or focus **Inspect** and use the arrow keys. Read the same UTC interval on both plots. Each panel gives the last economic mark and the latest receipt for that bar. Both scales adjust independently.
2. Change the time frame between one and five minutes or the displayed range between 15, 30 and 60 minutes. The cursor follows the selected minute into its enclosing completed bar when visible. Only complete intervals appear. A missing input leaves a gap. Rewind, step by one minute, scrub or play. The speed selector changes the nominal delay between requests. The client waits for the engine before advancing.
3. Select **Late CE mark** if you opened a call, or **Late PE mark** for a put. Inspect 05:21–05:22 UTC on the fresh fixture. The 05:21:45 mark arrives at 05:22:05. That option has a gap at minute 17 and in the 05:20–05:25 bar. The opposite premium and the underlying remain available. Switching to normal receipts restores the original scenario with the same price path.
4. Reload a saved URL in the same local profile to reopen the verified snapshot, selected contract, simulation, minute, interval, range, series and visible inspection point. Playback starts paused. A link alone cannot transfer the stored evidence. On a failure, **Retry chart** repeats the request. **Rebuild from snapshot** requests the normal scenario from the verified chain. Closing the dialog returns to the chain.

**What the engine computes.** The [scenario](../apps/engine/monument/intraday.py) starts at the first five-minute UTC boundary strictly after the cutoff. It rejects an hour extending to expiry or outside either contract's valid or known interval. It takes 240 samples at 15-second intervals. The first spot equals the snapshot. Subsequent log increments are `sqrt(v) × z − v/2` with `v = (fixture VIX / 100)² × 15 / 31536000`. A digest of the path version, snapshot cutoff and spot seeds a deterministic normal quantile for each step. This is a zero-drift modeling choice. The initial futures basis declines linearly to zero at the modeled futures expiry. Both European premiums use the average of the pair's fitted mid implied volatilities, the anchor rate and dividend yield and remaining ACT/365 time. No fitted volatility smile is forecast.

Spot, futures and options normally arrive 40, 80 and 120 ms after each mark. Each constituent minute accepts receipts through its close, inclusive. A late arrival cannot revise an earlier minute or its enclosing five-minute bar. Open, high, low and close use all four or twenty modeled samples. EMA20 seeds with 20 consecutive completed closes and then uses weight 2/21. A gap restarts its warm-up. Only 12 five-minute bars exist in this exercise, so their EMA20 stays unavailable. TWAP gives each sample 15 seconds of weight from the hour's start and stops for that stream at its first gap. These theoretical marks provide no traded volume, VWAP, fill prices or trade markers.

**Check the evidence.** Use **Export full simulation** to save all 60 minutes, including any time beyond the current cursor. This file contains future scenario values and is unsuitable as a point-in-time signal input. From `apps/engine` run `& ./.venv/Scripts/python.exe -B -m monument.tape $tape` with the absolute JSON path. The [reader](../apps/engine/monument/tape.py) checks canonical bytes, the evidence digest, both calculation files and the embedded snapshot, then regenerates every sample and bar. To verify a matching snapshot and simulation together, add `--tape $tape` to the [offline package command](#offline-replay-package). Use **Export snapshot** on the same chain that opened the simulation.

For an independent comparison, run `& $py -B research/validation/audit_monument_tape.py $developmentProfile $builtProfile` at the repository root after both browser checks. The audit requires byte-identical downloads at three widths, recomputes clocks, prices and indicators, and checks that only the selected option loses minute 17 and five-minute bar 4. It integrates discounted option payoffs against a normal density from −12 to +12 standard deviations, split at the strike. Its absolute tolerance is `1e-8` per price and indicator. This is an independent check on the delayed fixture within that integration range.

## Momentum and activity

Choose **Replay charts → Momentum & activity**. The replay pauses at the latest closed minute. The chart inspection cursor is independent. The activity slider moves through the saved prefix and never advances the tape. The price horizon changes both plotted series. The volume window changes the lots table. The five-minute agreement readout keeps a fixed horizon. Reload the URL in its original local profile to recover the tape, cutoff and scenario. Escape returns to the same chart.

**Try a controlled comparison.** On the fresh weekly fixture, choose the 25,000 call and delay its minute 17 mark. At minute 30 inspect baseline one-minute futures lots and then choose **8× volume · 30**. The 66 lots become 528 and five-minute relative volume changes from 1.096× to 2.752×. The call gets the same multiplier. Put activity, prices and the five-minute index score of about 0.753 stay unchanged. The two price scores almost overlap because this fictional future follows the index with a decaying basis. This example demonstrates the arithmetic only. It supplies no evidence of predictive value or independent market confirmation.

**Price measures.** The [engine](../apps/engine/monument/price_momentum.py) computes close-to-close simple and log returns over 1, 5, 15 and 30 minutes. Fit log levels to elapsed minutes with an intercept over h + 1 closes. The slope uses log points per minute. Squared correlation measures fit and is unavailable for a flat series. Divide the log move by the square root of h times the mean square of the previous 20 one-minute log returns, then apply tanh. The scale window ends at the start of the move. Scores first appear at closes 22, 26, 36 and 51. Suppress scores for mean square at or below 10⁻¹⁶ or any absolute one-minute log change above 0.05 in either window. The five-minute score follows the [attribution convention](#signal-breakdown).

- Wilder RSI seeds with 14 close changes. Update gains and losses with weight 1/14. Flat, all-gain and all-loss samples give 50, 100 and 0. True range includes the previous close. ATR is the mean of 14 true ranges. Compare close to EMA20 and TWAP on the original chart clock.
- Parkinson variance per minute uses 20 squared log high/low ranges divided by 80 log 2. The width ratio divides the latest ten squared ranges summed by the preceding ten summed. Small denominators suppress the ratio. Breakouts require a close strictly outside the previous 20 bars. For 20 log changes calculate lag-one correlation, population skew, excess kurtosis, same-sign share and opposite-sign count. Exclude zero pairs from sign statistics.
- The synthetic hour starts at 05:05 UTC on 14 December 2026. Opening gap uses assumed 11 December highs, lows and closes of 25,070 / 24,870 / 24,980 for spot and 25,112 / 24,909 / 25,032 for futures. The first 15-minute range appears at 05:20. The classic floor pivots and session extrema are reference levels. They establish no resting liquidity. Annualized basis uses (F/S − 1) divided by remaining ACT/365F years from the last mark to the monthly futures expiry.

**Activity assumptions.** The [generator](../apps/engine/data/activity_path.py) adds separate fictional 15-second prints, cumulative lot counters and open interest for the same future and the selected call and put pair. It treats each model mark as a print price and adds 40 ms to receipt time. Each contract has ten fictional prior weekday sessions. These serve as time-of-day references without adjustment for moneyness, expiry day or actual exchange holidays. The index has no traded volume. No positions, fills, signed trading flow or portfolio exposures are inferred.

1. [Difference](../apps/engine/monument/replay_flow.py) consecutive counters for the same contract from a zero start. Reject a decrease and any interval with a missing endpoint. A reset at minute 17 invalidates that minute and five-minute windows ending through 21. A missed final counter at minute 17 also invalidates minute 18 and five-minute windows through 22. A late option mark affects only the selected leg. Each affected stream loses session VWAP for the rest of the hour. Unaffected prints use lot-weighted prices.
2. Divide one or five minutes of lots by the mean of the ten matched windows. Calculate the z-score with population standard deviation and empirical rank as the fraction at or below the observation. Distinguish incomplete history, zero mean and zero variation. Five-minute agreement needs same-sign nonzero index and futures scores and futures relative volume at least one. A low ratio gives a thin-volume label. This status never authorizes a signal.
3. Keep the one-minute lot difference, open-interest change, premium change and premium acceleration separate. Compute signed and absolute spot delta and gamma with the frozen European model. The residual subtracts previous delta times the spot move from the premium move. Divide the premium move by previous delta for an equivalent index move only when its absolute value is at least 0.01. Missing premium endpoints suppress the comparison.

**Reproduce.** Use **Export momentum**, then close the panel and use **Export full simulation**. The [reader](../apps/engine/monument/momentum.py) verifies the original simulation, rebuilds the selected prefix and checks canonical bytes. From `apps/engine` run the first command below. From the repository root use the second to compare three desktop sizes in both browser profiles. The independent check uses NumPy and SciPy to reconstruct prices, sensitivities, counters, time boundaries and indicators. Add `--tape $tape --momentum $momentum` to the [offline package command](#offline-replay-package).

```powershell
& ./.venv/Scripts/python.exe -B -m monument.momentum $momentum $tape
& $py -B research/validation/audit_monument_momentum.py $developmentProfile $builtProfile
```

## CE / PE decision replay

Open **Replay charts → CE / PE decision replay**. The clock pauses at the latest closed minute, independently of the inspected bar. Minutes 1–44 leave time for the full exit window. The [engine](../apps/engine/monument/decisions.py) saves an immutable issue with only the observations available at that close. Export it before revealing, or use **Export original issue** in the review details. Choose **Reveal synthetic outcome** to request a separate record. The link restores the selected issue or review in that local profile. Escape returns to the same chart. A failed review leaves the frozen issue available for retry.

The call and put use the same strike, expiry and lot. The simulated book uses the anchor implied volatility and half-spread rounded up in ticks. Event and receipt times are UTC. A late receipt is absent at the issue deadline. The first 20 closes lack sufficient history. Quotes must pass instrument, tick, spread, time and one-lot liquidity checks.

The six hypothetical 15-minute moves pair EWMA spot shocks of −2, −1, 0, 0, +1 and +2 standard deviations with IV changes of −1.5, 0, −0.5, +0.5, 0 and +1.5 percentage points. Each reprices a synthetic exit bid against the issue ask. The fixed rule requires a positive mean and a worst loss within 25% of premium. It ranks passing legs by mean, then worst case, then side, or abstains. The spot comparison uses the sign of the average log return when the selected leg passes issue checks. No trade is the zero baseline. These scenarios do not estimate calibrated probabilities.

Each entry and exit window starts 250 ms after the close or the 15-minute target and runs for 30 seconds. Select the first eligible receipt by time and sequence with transport age at most three seconds. Net P&L buys one lot at ask and sells at bid, charging an illustrative ₹20 per side. Stress adds one adverse tick per side. The midpoint comparison excludes fees. A missing entry has no exposure. A missing exit leaves net P&L unknown and reports a zero-recovery loss floor. There are no orders, broker fills or live recommendations.

**Offline verification.** Export the full simulation from the chart. From `apps/engine` use the first two commands. A standalone replay checks internal consistency. The paired replay reconstructs the prefix and optional receipt windows against the supplied tape. Two tapes with identical observations in those intervals can match. This design keeps future data out of the issue identity. From the repository root run the third command for an independent calculation on a mature, liquid fixture.

```powershell
& .venv/Scripts/python.exe -B -m monument.decisions $issue
& .venv/Scripts/python.exe -B -m monument.decision_pair $issue $tape --review $review
& apps/engine/.venv/Scripts/python.exe -B research/validation/audit_monument_decisions.py $tape $issue $review
```

Add `--tape $tape --decision $issue --decision-review $review` to the [offline package command](#offline-replay-package), supplying the tape only once. Omit the decision review to verify only the original issue.

## Spot forecast

Select a contract, open **Replay charts** and choose **Spot forecast** at minute 30. This pauses the replay. The issue time follows the replay clock even when you inspect an earlier candle. All three models use **synthetic index spot** regardless of which contract or price series you selected. Trading stays disabled and the decision stays **NO SIGNAL**.

1. Switch between **Rolling**, **EWMA** and **Drift + EWMA**. Select a 5, 15, 30 or 60 minute horizon. The blue line shows the mean at the four targets and the shaded area connects their 5th and 95th percentiles. Between targets the lines are visual guides. The band gives no joint guarantee for the entire path.
2. Use **Export forecasts** to save the predictions through the issue time. Choose **Issue time** to score only earlier predictions already due. At minute 30 that gives five eligible five-minute results and no longer-horizon results. Use **+60 min** to reveal the full purple path. Expand **Class frequencies and error history** to inspect individual errors. **Export review** includes the frozen book and the revealed evidence. **Hide outcomes** restores the book. The replay clock never advances during review.
3. Try **Omit spot minute 17**. At minute 30 the forecast becomes unavailable. Advance the chart to minute 38 and repeat with the omission enabled. The last 21 closes now cover minutes 18–38 and the estimates return. An option-only delay in the chart leaves spot estimates unchanged.
4. Reload the page in the same local profile to reopen the saved book or review. Model and horizon selections reset. **Retry forecast** repeats a failed request. **Rebuild from chart** starts from the current chart without the omission. A missing tape needs its original profile. An incompatible calculation needs the matching version.

### Assumptions and scoring

Each issue uses up to 21 consecutive one-minute closes. The last event in each minute occurs 15 seconds before the close and must arrive by the close. A missing mark breaks the window. There is no interpolation, overnight crossing or annualization. The fictional series resets for each replay. The first 20 issues are warm-up in a complete series. Suppress estimates for a one-minute absolute log change above 0.05, a variance estimate at or below 10⁻¹⁶ or an absolute drift projection above 0.5 at the requested horizon.

For the 20 log returns `r = log(S_new / S_old)`, Rolling uses their mean square. EWMA starts with the mean of the first five squares and updates with `v = 0.94 v + 0.06 r²` for each remaining observation. It restarts from the moving window each minute. For h minutes each model uses a normal log return with variance `V = h v` and standard deviation `√V`. Rolling and EWMA set `μ = −V/2` for zero expected simple return. Drift + EWMA uses the same EWMA variance with `μ = h mean(r)`.

The [engine](../apps/engine/monument/forecast.py) reports the mean price `S exp(μ + V/2)`, its simple return, the expected absolute log change and the price quantiles `S exp(μ + z √V)` at the stated normal percentiles. It integrates probabilities below, inside and above an illustrative ±5 basis point **simple** return band. Exact boundary prices count as flat. The band has no cost or liquidity calibration. Unavailable estimates never count as flat observations.

Every prediction ID binds the model source, the timestamped input window and the horizon. The book also records its source tape, which contains the full fictional scenario. Only the fitting function is restricted to each issue prefix. The [review service](../apps/engine/monument/forecasts.py) verifies the frozen book before evaluating any outcomes. Beyond chart minute 60 it continues the same synthetic spot process at 15-second intervals for scoring only, up to minute 120. No subsequent prices appear in the frozen export. The scenario can be regenerated in advance, so this tests chronology and arithmetic only.

At each horizon, pending targets and incomplete paths are excluded. Empty groups have no scores. Realized variance RV is the sum of the next h one-minute squared log returns. QLIKE is `log(V) + RV/V`. Brier loss sums squared errors across the three class probabilities. Lower scores are better on identical targets. Log error is observed minus predicted log return. The review shows mean absolute error, the last five matched errors' signed mean when available, the fraction inside the nominal 90% interval and the predicted and observed marginal class frequencies. Overlapping observations from one synthetic path cannot establish calibration or trading skill. Session, expiry, implied-volatility and regime targets remain open.

**Verify the downloads.** From `apps/engine` use `& ./.venv/Scripts/python.exe -B -m monument.forecasts $file` with either absolute export path. Verification regenerates the synthetic chain, bars, book and any review and compares canonical bytes. To run both checks from an isolated extraction, add `--tape $tape --forecasts $frozen --review $review` to the [offline package command](#offline-replay-package) for the same snapshot. From the root run `& $py -B research/validation/audit_monument_forecasts.py $developmentProfile $builtProfile` after both desktop checks. The independent reader reconstructs the minute-30 experiment and its 60-minute reveal from the seed, explicit variance weights and SciPy distributions. It compares all six copies, tests absolute spot error below 10⁻⁸ points and requires errors below 10⁻⁸ for scores, probabilities and prices expressed relative to issue spot.

## Signal breakdown

Open **Spot forecast → Signal breakdown** on the desktop. The upper section uses the frozen book even after you reveal outcomes. The lower table is a separate experiment. Applying weights changes that experiment and records the available replay contributions at those weights. It cannot change a forecast, supply missing observations or enable orders.

**Check the replay.** The chart shows the momentum of the simulated NIFTY index at each minute close. Blank positions are unavailable. Expand **Signal methods and minute history** to read the values, time cutoffs and versioned equations. Six consecutive closes give the five-minute simple and log returns and the least-squares slope of log spot per minute. For the scale, take the 20 one-minute log returns ending at the start of that move. Multiply their mean square by five and take the square root. Momentum equals the hyperbolic tangent of the five-minute log change divided by that scale. It is a bounded description of the past move.

The first possible score is minute 26. The first 25 minutes are warm-up. A missing close interrupts the 26-close window. Omitting minute 17 suppresses momentum through minute 42. A one-minute absolute log change above 0.05 or prior mean square at or below 10⁻¹⁶ also suppresses it. An issue identifier alone cannot establish market coverage. The simulation lacks aligned member advances, option activity, futures open interest and sector returns. **NO SIGNAL** is required regardless of the example. No volume, regime assessment, confidence probability or directional forecast is inferred.

**Try the manual example.** Enter values as integer hundredths from −100 to +100 and weights as integers from 0 to 100. Choose **Apply weights**. The engine divides each weight by the positive total. The initial five contributions are +0.200, +0.175, +0.060, +0.090 and +0.075. They sum to **+0.600**. Try +100 and −100 for momentum and breadth with weights 3 and 1 and zero weight elsewhere. Leave the remaining values filled. The score is +0.500. Agreement is the absolute score divided by the sum of absolute contributions, or zero when that sum is zero. Here it is 50%, so the adjusted score is +0.250. The illustrative bands start at ±0.20 inclusive. These are descriptive choices with no calibration.

Clear a value and apply. The total becomes unavailable even if the missing component had zero weight and weight coverage remains 100%. The engine never renormalizes around missing inputs. All-zero weights are rejected. **Reset example** returns to the original settings. Unsaved edits have no export. A reload restores the last saved ID in the current link. **Retry breakdown** repeats a failed request. **Use defaults** starts a new request with the standard inputs.

**Reproduce the calculation.** Save **Export breakdown** and its matching **Export forecasts**. In `apps/engine` run `& ./.venv/Scripts/python.exe -B -m monument.attribution $breakdown $frozen` with absolute paths. This requires the original book and rejects a review. Add `--attribution $breakdown` to the [replay package command](#offline-replay-package) alongside the tape, forecast and review arguments. After both desktop runs use `& $py -B research/validation/audit_monument_attribution.py $developmentProfile $builtProfile` from the root. The reference checks the clock, scale, regression slope, contributions, conflicting inputs and missing-term behavior in all six copies, with absolute numeric tolerance 10⁻⁹.

## Volatility lab

On desktop, select a weekly or monthly option and open **Volatility lab** in its inspector. Use **Restore quotes** first if the expiry is incomplete. The engine replays the selected snapshot and builds the other expiry from the same synthetic scenario. Both books must agree on the cutoff, index, carry, source and reference marks. The original observation history stays unchanged.

- The two curves show fitted annual IV against log-forward moneyness. The dots and hollow diamonds are mid IVs on the selected side. Diamonds identify held-out strikes. Click a point or use **Quote leg** to inspect the quote. **Quote expiry** selects the book and its fitted maturity.
- The ATM table gives the two fitted maturities and seven interpolated ones. Choose an intermediate row to add the gold curve. The inspector stays on a quoted maturity. The ATM move proxy is spot × fitted ATM IV × √T, in points. It has no calibrated probability attached.
- **Price errors** plots theoretical premium less mid in rupees per unit. The shaded bar spans bid less mid to ask less mid. Points beyond that band show a model discrepancy. The fitted prices assume neither execution nor an independent forecast. Every quote, including a large miss, stays in the export.
- **Fit diagnostics and assumptions** shows the selected quote's weight, sensitivity, both stress fits and the minimum calendar change. The paired parity test compares D(F − K) with the interval from call bid less put ask to call ask less put bid. Quotes refer to the same strike and expiry. The interval omits fees and execution risk.

**Fit contract.** [The Python implementation](../apps/engine/monument/smile.py) uses the spot carry forward, ACT/365F, the anchor's annual continuously compounded rate and yield, and the [existing IV inversion](../apps/engine/qresearch/index_options.py). Define k = ln(K/F) and total variance w = Tσ². For each expiry fit w = a + b(100k) + c(100k)². Both sides of strikes 24,600, 24,800, 25,000, 25,200 and 25,400 receive zero weight. The 32 remaining quotes use the smaller displayed size in lots divided by the squared width of the bid–ask total variance interval. Normalize to unit sum. The objective is the weighted sum of squared total variance residuals. Held-out RMSE is computed on premiums of the ten excluded quotes per expiry. This measures interpolation on one book, with no independent trading or time-series test.

The fit rejects unusable inputs, a missing forward bracket, a singular normal system, an infinity-norm condition number above 10⁸ or nonpositive variance anywhere in the strike range. For row i the ATM IV derivative is the first coefficient's linear response to wᵢ times σᵢ/σ_ATM, holding weights fixed. The all-bid and all-ask stresses use the same weights and exclusions. Risk reversal is 25-delta call IV less −25-delta put IV using unadjusted spot delta. Butterfly is their mean less ATM IV. Both require both roots within coverage. A missing wing remains unavailable.

At a fixed k the seven interior tenors linearly interpolate total variance on the intersection of both strike ranges. The calendar diagnostic minimizes the difference between the two fitted quadratics over that whole interval. This follows the fixed-moneyness calendar criterion in [Gatheral and Jacquier, section 2](https://arxiv.org/pdf/1204.0646). Strike bounds, verticals, convexity and parity are checked separately at quoted strikes and on a finite fitted mesh. An empty warning list cannot certify arbitrage freedom between grid points. No maturity or strike extrapolation. [The study record](../apps/engine/monument/surface.py) preserves original books and flags separately.

**Replay and recovery.** Reopen the same chain and choose **Volatility lab** to reproduce its study ID. **Retry study** repeats the same request after a transport failure. Missing evidence requires reopening the saved synthetic snapshot. A source mismatch requires the matching code. Choose **Export study**. From `apps/engine` run `& ./.venv/Scripts/python.exe -B -m monument.surface $surface` with the absolute downloaded path. The verifier checks canonical bytes, ID, runtime, anchor, companion book and every recomputed output. Add `--surface $surface` to the [private replay packager](#offline-replay-package) with the exact original chain export to test the extracted implementation.

After development and built browser runs, from the root run `& $py -B research/validation/audit_monument_surface.py $developmentProfile $builtProfile`. The independent audit checks downloads at 1366×768, 1440×900 and 1920×1080. It computes IVs from raw bid, mid and ask with an independent Brent solver, uses a weighted polynomial least-squares fit, and compares repriced quotes, held-out errors and the support mask. Absolute limits are 10⁻⁹ for IV and 10⁻⁷ rupees for fitted premiums and holdout RMSE.

## Model and exercise

At the cutoff use actual elapsed seconds divided by 31,536,000 for time to expiry T. The fixture uses continuously compounded annual decimal rate r and yield q. Discount D = exp(−rT), forward F = S exp((r−q)T). For positive time and volatility σ, d₁ = [ln(F/K) + σ²T/2] / (σ√T) and d₂ = d₁ − σ√T. The discounted call equals D[FΦ(d₁) − KΦ(d₂)]. Put–call parity gives C − P = D(F − K). At zero variance the discounted payoff is deterministic. A half delta at the kink is a convention. Undefined derivatives remain unavailable.

The engine passes prepaid spot S exp(−qT) into the existing European kernel. Spot delta and gamma carry one and two discount factors for yield respectively. Calendar theta includes the derivative of prepaid spot. For Black-76, the forward is held fixed and rho per absolute rate is −T times the price. Mid sensitivities in the inspector are per unit, spot point, calendar day and percentage point of volatility or rate. The synthetic provider prices with the carry-derived forward. The displayed future is separate context and can have a different expiry. [BSM sensitivities](https://quantpie.co.uk/bsm_formula/bs_summary.php) and [Black pricing](https://quantpie.co.uk/black_formula/black_price.php) give the corresponding analytical conventions.

Bid, midpoint and ask are inverted independently on [0, 5] by bisection. Stop within 80 iterations with absolute price error at most 10⁻⁹ and volatility bracket at most 10⁻¹⁰. Conditions such as no finite bracket, bound violation or vega below 10⁻⁶ per percentage point have separate statuses. The displayed fit is a risk-neutral repricing of the quote. It supplies no independent forecast or estimate of profitability.

**Exercise.** Before switching scenarios, predict whether a late receipt can refresh the economic age of a bid. Compare event, receipt and cutoff in the inspector. Reconstruct one spread by subtracting bid from ask. For the complete expiry, sum put open interest and divide by the corresponding call sum. Explain why a missing call changes the denominator and why inserting zero would make the comparison unreliable. Check against the exported results. This exercise records no learner attempt or mastery claim.

## Storage and recovery

```mermaid
flowchart LR
    Adapter[Synthetic chain adapter] --> Contract[UTC and instrument checks]
    Contract --> Raw[Immutable observation artifact]
    Contract --> Fit[Quality and BSM inversion]
    Raw --> Silver[Validated Parquet partition]
    Fit --> Silver
    Silver --> Manifest[SQLite manifest]
    Manifest --> Gold[Immutable chain evidence]
    Gold --> Gateway[Authenticated engine and loopback gateway]
    Silver --> Duck[Bounded DuckDB read]
    Gold --> Duck
    Duck --> Gateway
    Gateway --> UI[Monument grid and inspector]
    Gold --> Replay[JSON verification in a clean process]
```

The existing evidence registry stores canonical observations, manifests and derived chain records in `<research profile>/evidence/registry.sqlite`. New partial indexes cover snapshot identity and the source, expiry and cutoff query. Quote partitions are under `evidence/chains/IN/options/<session>/synthetic-v1/<id>.parquet`. Each row includes the input digest, contract version, raw two-sided quote, quantities, volume, OI, time, sequence and quality reasons. All expected contracts get a row. Both sides use premiums per underlying unit in INR and quantities in units. Raw observations preserve other fields, including last trade time and previous OI. No files are served directly to browsers.

A new partition is read back and compared row by row, flushed, then published without replacement. The manifest binds SHA-256 and size to the observation ID and snapshot ID. A history row requires both the manifest and the committed result. An interruption can leave an unreferenced partition or an incomplete manifest. Repeating the same capture repairs that case only if bytes match. Preserve a suspect directory, stop the writer, and restore independently verified files and registry together into a fresh profile. Never edit a frozen record or discard a gap. For rollback keep the original engine and lock as well as the original profile. Earlier readers can ignore the additional artifact kinds. A digest cannot prove market authenticity.

## Isolated offline commands

From the repository root the following commands create an isolated synthetic profile, exercise both expiries and all five states, audit stored records and replay one export. Repeating capture with the same inputs is idempotent.

```powershell
$py = (Resolve-Path apps/engine/.venv/Scripts/python.exe).Path
$out = Join-Path (Resolve-Path outputs/verification) ('chain-' + [guid]::NewGuid().ToString('N'))
Push-Location apps/engine
& $py -m monument.capture --root "$out/profile" --synthetic --export "$out/packages"
if ($LASTEXITCODE -ne 0) { throw 'Capture failed' }
& $py -m monument.capture --root "$out/profile" --audit
if ($LASTEXITCODE -ne 0) { throw 'Check partition integrity' }
$file = Get-ChildItem "$out/packages" -Filter '*.json' | Select-Object -First 1
& $py -m monument.snapshots $file.FullName
if ($LASTEXITCODE -ne 0) { throw 'Snapshot replay failed' }
Pop-Location
```

Use `--cycle weekly --scenario stale` with `--synthetic` to materialize a single case. Export verification uses the matching installed code and runtime and never runs code from the package. Preserve the original canonical bytes. A reformatted file fails the byte check.

## HTTP interface

The browser uses the same-origin prefix `/integrations/engine/api/research/monument`. The gateway supplies the private engine credential. An example capture body is `{"provider":"synthetic-v1","cycle":"weekly","scenario":"fresh"}`.

| Method and relative path | Result |
| --- | --- |
| GET `/profile` | Available synthetic expiries, restricted FYERS status and disabled execution |
| POST `/discovery` | Offline request plan for the selected synthetic cycle and number of strikes per side |
| POST `/restore` | Rebuild an exact synthetic export from its selection, content ID and original byte digest |
| GET `/schedule` | Read-only local replay status, lease heartbeat, verified event chain and snapshot receipts |
| GET `/monitor` | Schedule and latest supervisor invocation from one transaction, including attempt, interruption reason, exit code and heartbeat |
| POST `/monitor/subscription` | A verified snapshot or resume frame and a single-use grant tied to the local origin |
| WebSocket `/monitor/stream` | Read-only capture updates with a required acknowledgement for each frame |
| GET `/monitor/export/{head}` | Canonical capture history and session events pinned to the displayed schedule head |
| GET `/coverage` | Retrospective aggregates, report and mapping digests, futures and option expiry coverage, UTC receipts |
| GET `/coverage/receipts` | Counts at each distinct UTC receipt, including the number of IDs associated with more than one set of terms |
| GET `/coverage/as-of/{cutoff}` | Aggregate JSON attachment containing only reports received by the specified UTC instant, e.g. `2026-12-08T03:40:33.206674Z` |
| POST `/snapshots` | Content-addressed ID and typed chain including per-leg quality and fit diagnostics |
| GET `/snapshots/{id}` | Stored result after digest verification |
| GET `/snapshots/{id}/history/{contract}` | Bounded newest-first observations for a contract belonging to this snapshot |
| GET `/snapshots/{id}/export` | Canonical JSON attachment |
| POST `/tapes` | A synthetic simulation from snapshot ID `anchor`, selected `contract` and `latency` of `regular` or `delayed`. Returns the first 30 completed minutes |
| GET `/tapes/{id}/frames/{minute}` | Verified closed bars through virtual minute 1–60 |
| GET `/tapes/{id}/export` | Canonical JSON for the entire synthetic hour and embedded chain |
| POST `/decisions` | Freeze a synthetic issue with `{"tape":"<tape ID>","minute":30}` for minutes 1–44. |
| POST `/decisions/{id}/reviews` | Supply `{"tape":"<tape ID>"}` to review a matching issue. |
| GET `/decisions/{id}` | Read the saved issue or review from this profile. |
| GET `/decisions/{id}/export` | Download canonical JSON with the record ID in its filename. |
| POST `/momentum` | Freeze closed observations with `{"tape":"<tape ID>","minute":30,"scenario":"normal"}`. Use minute 1–60 and normal, surge, late or reset |
| GET `/momentum/{id}` | Rebuild the saved price and activity study from its tape |
| GET `/momentum/{id}/export` | Download the closed bars, activity inputs, feature definitions, per-minute digests and measures |
| POST `/forecasts` | Freeze a book with `{"tape":"<tape ID>","minute":30,"gap":false}` at minute 1–60 |
| POST `/forecasts/{book}/reviews` | Review a frozen book with `{"advance":60}`. Allowed advances are 0, 5, 15, 30 and 60 minutes |
| GET `/forecasts/{id}` | Reconstruct a forecast or review by its saved ID |
| GET `/forecasts/{id}/export` | Download the full book and any associated review for this ID |
| POST `/attributions` | Save a diagnostic with `{"book":"<frozen ID>","weights":[25,25,20,15,15],"example":[80,70,30,60,50]}`. Order is momentum, breadth, options, futures and sector. Use null for a missing example value |
| GET `/attributions/{id}/export` | Recompute from the stored forecast, check the ID and download the canonical study |
| POST `/breadth` | Save paired cases from `{"anchor":"<snapshot ID>","late":false}`. Set late to true for the missing closing trade |
| GET `/breadth/{id}` | Recompute and reopen a saved pair in this profile |
| GET `/breadth/{id}/export` | Canonical study including original chain, version, synthetic inputs and results |
| POST `/correlation` | Save an ATM study with `{"anchor":"<snapshot ID>","shape":"broad","stress":"base","shrink":false,"simulation":{"names":50,"volatility_pct":25,"rho_bp":4000}}`. Alternate shape `concentrated`. Alternate stresses `stale`, `late`, `high_index`. Use null for the exact negative bound or the single-stock case |
| GET `/correlation/{id}` | Verify and reopen an immutable study |
| GET `/correlation/{id}/export` | Download the canonical study with the original chain, members and experimental books |
| POST `/direction` | Record a synthetic study using `{"window":"rolling","scenario":"complete"}`. Alternatives are `expanding` and `late` |
| GET `/direction/{id}` | Reconstruct a direction study and check every stored forecast |
| GET `/direction/{id}/export` | Download the registered design, raw panels, training records, predictions and matched outcomes |
| POST `/variance` | Same two selection fields as direction. Runs the separate variance experiment |
| GET `/variance/{id}` | Reconstruct a variance study and verify the original predictions |
| GET `/variance/{id}/export` | Download the registered design, sessions, estimates and matched losses |
| POST `/surfaces` | JSON with only `anchor` set to a complete synthetic snapshot ID. Returns the study ID, quoted nodes, fit diagnostics and nine term slices |
| GET `/surfaces/{id}/export` | Canonical study, complete weekly and monthly packages and calculation identity |

Unknown fields or malformed selections fail validation. Missing evidence returns 404, failed integrity checks or a restricted FYERS selection return 409, and storage or capture failures return 503. Discovery, restore, simulation and surface requests have a 1,024-byte gateway limit. Retry reads and identical fixture captures safely. A synthetic choice is always explicit in the request. No automatic provider fallback exists.

## Scheduled offline replay

The separate [worker](../apps/engine/monument/worker.py) plays the five synthetic time slices in order. At each slice it publishes the requested expiries in weekly then monthly order. The default delay between slices is five seconds plus publication time. The fixture timestamps never change when playback speed changes. The actual recording time is stored separately. The process stops when the bounded sequence ends. It never connects to a provider.

From the repository root, set `$py` and `$out` as above. The following run pauses after two publications and resumes with the same plan.

```powershell
$profileRoot = Join-Path $out 'scheduled'
Push-Location apps/engine
& $py -m monument.worker --root $profileRoot --synthetic --interval-ms 250 --budget 2
if ($LASTEXITCODE -ne 0) { throw 'Check worker status' }
& $py -m monument.worker --root $profileRoot --synthetic --interval-ms 250
if ($LASTEXITCODE -ne 0) { throw 'Check resume' }
& $py -m monument.worker --root $profileRoot --verify
if ($LASTEXITCODE -ne 0) { throw 'Check evidence' }
Pop-Location
```

To inspect the schedule from Monument use the same research profile in the worker and gateway. Set `Q_FLAGSHIP_DATA` to the absolute profile directory in the launcher environment before starting the gateway. Open **Capture log** in the footer. The visible log follows new events even if the recorder was paused when you opened it. Select a saved row to inspect that exact chain. **Snapshot history** also includes manual captures and is local to the browser. The worker log is shared. An empty profile has no scheduled receipts.

- One profile retains one frozen plan. Choose `--cycle weekly`, `monthly` or `all`, a 100–60,000 ms interval and a per-invocation budget of 1–10 publications. Use a separate profile for a different plan. Ctrl+C requests a pause at a safe boundary. A complete repeat verifies the same evidence and adds no events.
- The [schedule](../apps/engine/monument/schedule.py) uses a 12-second SQLite lease, refreshed during playback waits at most a second apart. The cursor advances only with the linked receipt. A crashed writer can leave a published file without a receipt. After expiry repeat the same command to verify prior receipts and complete that slot. A late worker cannot move the cursor. The metadata view checks the event hash chain and clock. Run `--verify` for full partition, input and computation checks. Check both exit status and reported state. A verified paused prefix is still incomplete.
- Transient publication I/O gets at most three attempts, with delays of 250 and 500 ms plus up to 100 ms jitter. A gap stops the job. Recheck disk, clock, worker source, profile permissions and the original snapshot dependencies before resuming. An unavailable registry can prevent even the gap event from being recorded. Treat an expired heartbeat as an interruption. Preserve and isolate inconsistent data. Restore the previous complete profile and matching code to a fresh directory for recovery.

### Supervised recovery

For automatic recovery of the same offline schedule, use the [supervisor](../apps/engine/monument/supervisor.py) from `apps/engine`. Choose an unused profile for a new plan or reuse exactly the original settings to continue a paused prefix.

```powershell
& $py -m monument.supervisor --root $profileRoot --synthetic --interval-ms 250 --restarts 2
if ($LASTEXITCODE -ne 0) { throw 'Inspect the supervisor and capture journals' }
& $py -m monument.worker --root $profileRoot --verify
if ($LASTEXITCODE -ne 0) { throw 'Check the saved profile' }
```

One local OS lock permits one supervisor per profile. The [child](../apps/engine/monument/managed.py) receives a fixed replay plan and a stop pipe. Its environment allowlist omits provider credentials and gateway tokens. Ctrl+C requests a pause. Pipe closure also signals a pause if the parent disappears. On a stalled shutdown the supervisor waits four seconds before terminating its own child. An interrupted publication can remain uncommitted until a safe replay. No other process is stopped by PID.

The launch deadline is 25 seconds. A running worker has a 12-second lease. Only an unexpected exit or a timeout can trigger automatic retry. The supervisor waits for the original lease to expire, checks the cursor, ownership, source and earlier receipts, and retains the remaining publication budget. An explicit gap, changed source, conflicting ownership or integrity error requires investigation. Choose 0–3 restarts per invocation. A new invocation cannot claim an active recorder. A completed schedule verifies without another run.

Open **Capture log** to inspect the latest supervisor attempt alongside the schedule. **Supervisor evidence** shows its source, run and heartbeat. The [journal](../apps/engine/monument/supervision.py) records transitions and incident codes separately from the existing capture history. A supervisor heartbeat at least eight seconds old during an active phase is treated as expired. After an interruption, check the process and evidence before resuming. An old heartbeat or a saved record alone cannot establish process liveness.

The browser has no worker start or stop API. The supervisor is a foreground CLI for the bounded synthetic feed. The installed Windows host, continuous provider ingestion, trading services and account reconciliation remain outside this check.

### Capture stream and offline log

The [browser](../apps/web/lib/monument-watch.ts) retains the last verified result with a warning during a disconnect. Hidden tabs suspend the connection. Returning to the tab resumes from its previous cursor. At most four retries use 0.5, 1, 2 and 4 second delays plus up to 150 ms jitter, with a ten second response deadline. A mismatch hides the results. Check the profile and original source before **Retry check**. **Refresh** requests a new snapshot. Closing the dialog releases this connection and leaves the recorder alone.

1. POST `{"cursor":null}` to the subscription resource. To resume send the exact last verified cursor under the same key. It contains the profile channel, source digest, schedule sequence and step hash. Sequence zero has a null head. The [engine](../apps/engine/monument/channel.py) checks the worker and supervisor in one SQLite read transaction. The grant expires after 15 seconds. Limit is 32 pending and eight open per engine. A rejected origin or upgrade returns 403, a divergent history 409, a body over 1024 bytes 413 and a full grant pool 429.
2. The [gateway](../apps/gateway/capture-stream.mjs) checks loopback host and origin before accepting the exact WebSocket path. The browser offers `monument.watch.v1` plus a single-use grant as a separate subprotocol. The Vite path uses `vite.monument.watch.v1` to keep the development proxy in charge of the socket. The relay maps this to the same engine protocol. The engine authenticates the gateway and consumes the origin-bound grant. Only the protocol name is echoed. No ticket appears in the URL or stored logs.
3. Version 1 frames in scope `research.monument.capture` include a UTC observation time, cursor, status and ordered changes. A matching head gives a heartbeat. A verified earlier head gives the missing hash-linked steps, or a full refresh for gaps over 64. The [client](../apps/web/lib/monument.ts) checks ordering, times, identities and the saved receipt prefix. Only the echoed cursor and observation time acknowledge a frame. There is one outstanding frame, a seven second timeout and a 750 ms wait after acknowledgement. Close codes 1008 and 4009 indicate invalid acknowledgement or journal. Code 1013 allows retry. This channel reports synthetic recorder activity. It carries no market ticks or orders.

Use **Export capture log** while connected to a current scheduled replay. The server rechecks the selected head, records UTC time and validates both journals before returning up to 4096 entries per journal and 4 MiB total. An intervening schedule change returns 409. Refresh and export the current version. A 413 leaves individual snapshot downloads available. With `$file` set to the absolute path of the downloaded JSON, from `apps/engine` run

```powershell
& $py -m monument.capture_log $file
if ($LASTEXITCODE -ne 0) { throw 'Check the original bytes and matching source' }
```

The [offline reader](../apps/engine/monument/capture_log.py) checks canonical bytes, digests and link order and reconstructs the schedule in memory without opening the source profile. The session journal includes connection, interruption, rejected cursor and acknowledgement outcomes. A session without a close may have been open at export or interrupted. This count cannot establish liveness. The archive excludes the private channel nonce, grants, credentials, raw quotes, partitions and supervisor history. Keep the original profile for `monument.worker --verify` and the individual snapshots for calculation replay. Retain the file digest separately for comparison. The archive has no external signature.

For independent verification of the scripted interruption, set `$run` to the completed `monument-ui-*` folder printed by the Edge test below. From the checkout root run

```powershell
& $py -B research/validation/audit_monument_stream.py $run
if ($LASTEXITCODE -ne 0) { throw 'Capture history disagrees with the browser or storage' }
& $py -B research/validation/challenge_monument_stream.py $run
if ($LASTEXITCODE -ne 0) { throw 'Check rejection of altered evidence' }
```

The [independent audit](../research/validation/audit_monument_stream.py) uses the Python standard library to compare the browser's recorded frame sequence and acknowledgement count with the downloaded schedule, raw SQLite event chains, supervisor takeover, observation artifacts and ten Parquet digests. It expects the specific pause at two receipts and process exit at four. The [alteration test](../research/validation/challenge_monument_stream.py) works on a disposable copy and must reject five substitutions. Acknowledgement counts come from the browser test. They cannot prove delivery outside this run.

## Historical derivatives coverage

Choose **NSE reports**, set **Reports received through · UTC**, then choose a session. The list includes only sessions with a report received by that instant. **Before the first receipt** clears the table. **Latest** restores the full local release. The futures line gives the reported expiry dates in order. For each option maturity, CE and PE count reported calls and puts. A pair means both sides appeared at the same strike and expiry. A single means exactly one appeared. Volume zero counts individual option rows, including rows that also belong to a pair. Open **Archive evidence** to inspect the report and mapping hashes, the digest of the visible report set and the two reader identities. Closing this view preserves the synthetic chain selection.

The source is the local collection of [NSE derivatives reports](https://www.nseindia.com/all-reports-derivatives), in the exchange's [UDiFF format](https://www.nseindia.com/static/resources/forms-formats-members). Coverage is **partially verified** across 91 final reports from 3 August through 11 December 2026. The original UTC receipt timestamps span 8–13 December. In particular the August archive arrived after the September–December files. No report establishes what was known on its trading date. The [dated reader](../apps/engine/data/nse_fo.py) checks the actual receipt for retrospective filtering. The browser receives the full aggregate study and filters it locally. The engine independently selects the eligible subset for each export. Neither supplies input to trading decisions.

| Local measurement | Result |
| --- | ---: |
| IDF futures rows | 273 |
| IDO option rows | 169,528 |
| Paired strikes across session and expiry | 83,700 |
| Strikes with one side reported | 2,128 |
| Option rows reporting zero volume | 69,657 |
| Distinct instrument IDs | 6,200 |
| IDs associated with more than one set of terms | 409 |

Each report had three futures maturities and 18 option maturities. The 409 count compares expiry, strike, side and lot across the observed sessions. An integer ID alone is unsafe for a historical join. Reject duplicate IDs or economic keys within a report. Check the exact member, header, source, segment, trading and business date, session, expiry fields, terms, positive underlying, activity and OI domains. Check OHLC ranges on rows with reported volume. A zero-volume row can have a zero opening price. No price or activity value is used as a fill. The packaged audit retains counts, dates and hashes only. Raw exchange archives stay private. Missing opposite sides can reflect the reported universe. Proving complete listed coverage requires the independent dated contract masters. Bid, ask, spread, depth, quote age, timestamps of trades, listing intervals and real-time rights remain unverified.

The [verification script](../research/validation/nse-derivatives/audit.py) validates the original three pinned receipt files and each ZIP against the corresponding URL, length and digest. Python reads every row. DuckDB independently parses the checked CSV member and reconciles counts by expiry, futures maturities and token reuse. These checks share the same exchange bytes. They provide no independent price source. Each invocation uses a temporary directory for a single CSV at a time. From the root, with the original private inputs and a fresh verification directory, run the following.

```powershell
$py = (Resolve-Path apps/engine/.venv/Scripts/python.exe).Path
$inputs = '.data/flagship/reference-inputs/nse-reference-2026-12-07'
$out = Join-Path (Resolve-Path outputs/verification) ('fo-' + [guid]::NewGuid().ToString('N'))
& $py research/validation/nse-derivatives/audit.py $inputs --root $out
if ($LASTEXITCODE -ne 0) { throw 'Check derivative receipts and reader versions' }
& $py -m pytest apps/engine/tests/test_nse_fo.py
if ($LASTEXITCODE -ne 0) { throw 'Check dated identity and transport' }
```

The CLI compares canonical bytes with the frozen release and registers the matching result. Use `--output NEW_PATH` for a separate candidate file. The API returns 409 on a digest or parser mismatch and 503 on missing storage. Restore the matching package and reader together. Changes require a new evidence release.

### Dated instrument IDs and report exports

The [identity reader](../apps/engine/data/nse_identities.py) treats a numeric instrument ID as local to one NIFTY report. It requires the archived session, an exact UTC knowledge cutoff and a matching report hash. It never fills from another session. The reported terms digest covers provider, parent, type, expiry date, strike, side and lot. The version also binds the numeric ID, session, receipt time and original report and mapping digests. Equal terms alone cannot establish continuity across expiries, adjustments or listings.

| UTC cutoff | Visible reports | Option and futures rows | IDs with different terms / distinct IDs |
| --- | ---: | ---: | ---: |
| 8 Dec 2026 03:40:33.206674 | 1 | 1,534 and 3 | 0 / 1,537 |
| 8 Dec 2026 03:40:34.123803 | 9 | 14,366 and 27 | 34 / 2,231 |
| 12 Dec 2026 14:36:22.947610 | 70 | 133,498 and 210 | 314 / 5,390 |
| 13 Dec 2026 13:06:52.108407 | 91 | 169,528 and 273 | 409 / 6,200 |

The last receipt covers 6,609 distinct combinations of reported terms. None had multiple numeric IDs in these reports. The [rebuild](../research/validation/nse-derivatives/identities.py) checks each file against the original receipts, recomputes the mapping and compares each row with a second CSV reader. A DuckDB query independently ranks first appearances and counts the second association in each direction once. Reports sharing a receipt become visible together. These counts measure conflicts in undated joins, without attributing a cause. The public package contains counts and digests only.

From the checkout root, with `$inputs`, `$out` and `$py` as above, use the original private files to rebuild the release. For a local lookup, set `$session` to the exact ISO session date, `$instrumentId` to the integer from the report, and `$cutoff` to the UTC knowledge instant including the trailing Z. Exit 3 indicates no reported mapping available at that cutoff. Exit 2 indicates invalid input or an archive problem.

```powershell
& $py -B research/validation/nse-derivatives/identities.py $inputs --root $out
if ($LASTEXITCODE -ne 0) { throw 'Check the release and original report bytes' }
& $py -B research/validation/nse-derivatives/identities.py $inputs --session $session --token $instrumentId --cutoff $cutoff
if ($LASTEXITCODE -eq 3) { Write-Output 'Mapping unavailable' }
elseif ($LASTEXITCODE -ne 0) { throw 'Check session, instrument ID, cutoff and archive' }
```

Choose **Export reports through cutoff** for a JSON attachment without private mappings or prices. Set `$file` to its absolute path. In `apps/engine` run `& $py -B -m monument.receipts $file` and check the exit code. The [reader](../apps/engine/monument/receipts.py) reconstructs the requested cutoff from the matching aggregate release and compares canonical bytes. A cutoff earlier than the first receipt gives an empty report list and unavailable totals. UTC instants accept up to six fractional digits. Retaining the original exchange files is necessary to repeat the separate mapping audit.

## Restore a snapshot

Use **Export snapshot** and keep the exact JSON bytes. In the destination profile open **Data access**, then choose the file. The browser reads up to 8 MB, checks the synthetic header and sends the cycle, scenario, provider label, evidence ID and SHA-256 to the local engine. It sends no quotes, source text, file name or path. [Restore](../apps/engine/monument/restore.py) regenerates the selected deterministic inputs and analysis from the installed runtime and compares both hashes before publishing the normal registry and Parquet records. This proves reproducibility within the versioned fixture set. An identical fixture can be generated independently. The hash does not attest to who supplied a file.

Changed whitespace, a changed result, an incompatible runtime or relabeled data fail the comparison. Keep the original file, retry with the matching installation or choose another export. A failed import leaves the open chain unchanged. Capture journals, NSE report downloads, provider responses and arbitrary JSON are outside this import contract.

For a clean local profile, set `$file` to the absolute export path and `$profile` to a fresh destination. In `apps/engine` use the installed virtual environment and check the returned IDs.

```powershell
$py = (Resolve-Path '.venv/Scripts/python.exe').Path
& $py -B -m monument.snapshots $file
& $py -B -m monument.restore $file --root $profile
```

### Offline replay package

The Python wheel omits the repository-level dependency lock required by snapshot identity checks. The [replay packager](../research/validation/build_monument_replay.py) builds in a temporary source copy and checks an explicit list of wheel members against the checkout. It includes those files, the exact lock and a digest manifest in a private ZIP. It deliberately excludes the gateway, provider transports, accounts, raw market reports, user exports, interpreter and third-party packages. Use the matching Python environment. The ZIP is a local verification tool and has no installer or code signature.

From the root, set `$py` to the absolute engine interpreter path, `$file` to a synthetic export, `$reports` to a dated aggregate export and `$zip` to a new ZIP path in an existing private directory. The build checks rejection with the lock missing, snapshot replay, restoration in a fresh profile and report replay. It writes only after all checks pass.

```powershell
& $py -B research/validation/build_monument_replay.py --snapshot $file --reports $reports --out $zip
Get-FileHash -LiteralPath $zip -Algorithm SHA256
```

Before using a transferred copy, confirm its SHA-256 against the trusted build receipt. Extract to a new directory and run the replay commands above from that directory using the original absolute interpreter path. Do not run code from an untrusted ZIP.

## Provider review on 17 December 2026

**FYERS is restricted for this use.** Section 11 of the [API terms](https://fyers.in/terms-and-conditions-api) prohibits using exchange data for separate charting and technical tools, paper trading and virtual trading. Section 12 imposes written consent conditions on specified copying, database and redistribution activities. No separate grant covering FES has been verified. The [purpose check](../apps/engine/data/fyers_policy.py) denies the publisher before credential access and excludes new FYERS archive loads. The [paper gateway](../apps/gateway/paper-feed.mjs) refuses even saved FYERS files. No configuration flag, account token or plan changes these decisions. Retain historical evidence. Do not reclassify a source to bypass a restriction.

These are documentation checks. No provider data was acquired. Account, plan, entitlement, timestamp fidelity, actual fields, available sessions, quotes, expiry coverage and rate-limit headers are unknown.

| Capability | Public contract checked | What remains open |
| --- | --- | --- |
| Identity and session | [Owner login](https://support.fyers.in/portal/en/kb/articles/can-i-automate-my-api-login) requires daily manual two-factor authentication. The [daily symbol master](https://support.fyers.in/portal/en/kb/articles/where-can-i-find-the-most-up-to-date-symbols-for-different-exchanges) documents 21 headerless CSV columns including token, ticker, lot, tick, parent, expiry, strike and side. JSON adds trading status and freeze quantity. | F01 and F02 remain open. No authenticated read, renewal, dated identifier reconciliation, settlement rules or last trading instant verified. |
| NIFTY chain | [V3 chain documentation](https://support.fyers.in/portal/en/kb/articles/how-do-i-fetch-option-chain-data-with-greeks-using-the-api) describes the underlying row, option rows, VIX, OI, previous OI and optional IV, delta, gamma, daily theta and vega per IV point. | A future price in the underlying row does not establish maturity. No verified rho, depth sizes, exact clocks or live surface. |
| Quote and depth | [Quote comparison](https://support.fyers.in/portal/en/kb/articles/how-can-i-get-historical-data-for-a-symbol-over-a-specific-date-range-using-the-history-api) identifies current price, bid, ask and daily range. [Data socket](https://support.fyers.in/portal/en/kb/articles/how-can-i-use-the-data-websocket-in-api-v3-to-access-real-time-data-14-12-2026) describes price updates, lite mode and five levels per side, with deeper books on a separate socket. | REST wire fields, latency and socket continuity untested. No traded index depth, volume or VWAP inferred. |
| Active and expired history | [Active candles](https://support.fyers.in/portal/en/kb/articles/how-can-i-get-historical-data-for-a-symbol-over-a-specific-date-range-using-the-history-api) start at the interval epoch. Daily requests span up to 366 days and minute requests up to 100. [Expired contracts](https://support.fyers.in/portal/en/kb/articles/how-do-i-get-data-for-expired-f-o-contracts) require separate expiry and contract discovery, then history. | Candle support supplies no proof of historical two-sided books, corporate actions, point-in-time availability or complete history. The dormant daily transport requires revalidation before reuse. |
| Quotas | Published [plan limits](https://support.fyers.in/portal/en/kb/articles/what-are-the-fyers-api-rate-limits-for-standard-and-prime-plans) for data calls per second, minute and day are 5, 50 and 5,000 on Standard and 10, 500 and 500,000 on Prime. The expired endpoint lists a separate Standard daily cap of 10. | No plan selected. The current provider request budget is zero. Check the actual tier, data windows and retry headers before any permitted transport. |

In **Data access** change **Strikes per side** and expand **Discovery parameters**. The [offline adapter](../apps/engine/data/fyers_chain.py) models a nearest-expiry request and uses the exact identifier from a synthetic expiry list for the selected date. Unknown dates, duplicate IDs, malformed inputs and spans outside 1–50 fail. A span of 20 requests 82 legs if all 41 strikes have both sides. Previewing a larger span leaves the 42-contract fixture unchanged. Observed provider coverage remains unknown. No request goes to FYERS.

The next external test needs explicit permission covering the intended uses and storage, or a separately approved source with equivalent rights. Record instrument scope, time validity, retention, export and redistribution boundaries, verify the account and plan, then perform an authorized read with a redacted receipt. Reconcile that capture against an independent dated master before enabling any downstream path. No credentials are needed for local replay.

## Earlier data access review on 14 December 2026

The 17 December review above supersedes this setup assessment.

The public [login description](https://support.fyers.in/portal/en/kb/articles/how-does-the-authentication-and-login-flow-work-for-user-apps-on-fyers) and [login restrictions](https://support.fyers.in/portal/en/kb/articles/can-i-automate-my-api-login) describe an owner login and expiring credentials. Review [terms](https://fyers.in/terms-and-conditions-api), [plan limits](https://support.fyers.in/portal/en/kb/articles/what-are-the-fyers-api-rate-limits-for-standard-and-prime-plans) and the [symbol master](https://support.fyers.in/portal/en/kb/articles/where-can-i-find-the-most-up-to-date-symbols-for-different-exchanges) against the actual data-only account before capture. Confirm any required consent for database use, retention, display and export. Keep credentials in the private publisher environment. Never paste tokens into chat, URLs or browser code.

The [expired-contract interface](https://support.fyers.in/portal/en/kb/articles/how-do-i-get-data-for-expired-f-o-contracts) describes candle history. It does not establish availability of historical bid and ask snapshots. No authenticated chain schema, quota, renewal receipt, rights agreement, exchange calendar or current listing was verified. The live adapter, full contract discovery, external import, supervised polling, streaming, real-data acceptance, paper activation and Windows distribution are open. No synthetic scenario advances F01–F25.

## Local preview of the production build

The development launcher above remains available. To inspect the built Monument page with the local synthetic adapter, use the existing Node 24 and Python 3.12 checkout. From the repository root in PowerShell run

```powershell
Push-Location apps/web
try {
  node node_modules/vinext/dist/cli.js build
  if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
  node scripts/serve-built.mjs --preview
} finally { Pop-Location }
```

Open the printed loopback URL. The preview starts on an available port. Passing a specific port after `--preview` requests that port and refuses an occupied listener. Use a separate browser profile if testing stored preferences. Every invocation creates a new data directory under `outputs/verification/monument-preview-*`. The gateway admits the synthetic chain, offline status, an empty catalogue and empty project list. Account, provider and assistant operations are unavailable. FES links can display local evidence. Use the standard launcher for normal research. The direct preview starts no installed service. Ctrl+C or closing the input stream requests shutdown. Closing a browser tab leaves the terminal process running.

The [local server](../apps/web/scripts/serve-built.mjs) loads the actual Sites server bundle and hashed client assets. The browser listener handles existing application paths on 127.0.0.1 and dispatches integrations to the gateway object owned by this process. The gateway's distinct callback listener accepts only the two existing engine read routes, subject to the owner token. The browser cannot set that header. Unexpected origins, proxy headers, unknown upgrade paths and server files are refused. The user-supplied PNG is served unchanged in both build modes. No public network binding, service worker, shortcut, .NET host or installed-profile migration is part of this preview.

For the integration checks build first and then run `node --test scripts/verify-local-build.mjs` and `node scripts/verify-monument.mjs --built` from `apps/web`. Browser tests use local Playwright and Edge as in the development workflow. The second command injects isolated services into the same server for a full cross-launch check. The developer workflow remains `node scripts/verify-monument.mjs`. Both interrupt the actual socket and a dedicated recorder child, compare recovered receipts and replay the downloaded capture log in another process. Run `node --test tests/monument-stream.test.mjs` for malformed frame cases and `& $py -m pytest tests/test_monument_channel.py` from `apps/engine` for the engine boundary and log integrity checks.

## Windows developer entry

The [WebView2 developer host](../apps/desktop/README.md) uses the built preview with fresh synthetic storage. The isolated Node service has been tested in Edge with direct FES and Monument entry. Application Control blocked the first unsigned host launch. Native windows, taskbar behavior, installed shortcuts and persistent profiles remain unverified. The browser commands above work independently of the native build.
