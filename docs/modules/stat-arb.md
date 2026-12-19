# Cointegration-Based Statistical Arbitrage

[Flagship Financial Engineering System](../../README.md#four-system-research-results) · [Research review](../four-system-results.md#stat-arb) · [Run the study](#run-the-study)

This project tests whether a combination of stock prices tends to return to a stable relationship after a divergence. It separates two decisions. **Does the spread qualify for trading?** If it does, can a trading rule capture enough convergence to cover costs?

## Historical results

| Experiment, 2021–2025 | Formation screen | Outcome |
| --- | --- | --- |
| Six-stock Johansen basket | 3 of 10 fits qualified | **+0.73% cumulative**, +0.15% CAGR, 0.082 Sharpe, −2.80% maximum drawdown |
| Coca-Cola and PepsiCo | 0 of 10 fits qualified | Cash throughout, undefined Sharpe |
| 36 peer pairs across six groups | 0 of 360 tests passed both stability and multiple-testing screens | No funded pair trades |

The positive result came from a standalone basket of KO, XOM, JPM, MSFT, JNJ and WMT. Its weights were estimated every 126 sessions after 504 initial observations. The account made decisions every 21 sessions. Only 152 of 1,255 daily returns were nonzero.

### What execution costs change

| One-way trading cost | 0 bp | 2 bp | 5 bp | 10 bp | 20 bp |
| --- | ---: | ---: | ---: | ---: | ---: |
| Five-year basket return | +1.22% | +1.03% | +0.73% | +0.26% | −0.73% |

Each run includes 3% annual borrow. The small gain at 5 bp disappears at 20 bp. The estimated daily mean return interval includes zero. [Basket implementation](../../research/performance/run_controls.py) · [Fit records](../../research/performance/results/controls-v1/fits.json) · [Daily account ledger](../../research/performance/results/controls-v1/daily.csv)

## From prices to positions

1. Fit a hedge vector on historical log prices. Use Engle–Granger for pairs or a Johansen trace test for multiple securities.
2. Compute the spread as the weighted sum of log prices. Subtract its preceding rolling mean and divide by its preceding rolling standard deviation to obtain a z-score.
3. For the nested study, tune eligible rules on inner validation data. Keep the outer test period separate. An ineligible spread receives no capital.
4. Send targets to the next eligible close. Track whole shares, borrow, collateral, slippage and commissions in the [account engine](../../apps/engine/qresearch/equity_account.py).

![Spread discovery diagnostics for the broader peer-group study](../../research/performance/figures/spread-diagnostics.png)

[Peer-group discovery](../../research/performance/run_spreads.py) · [Synthetic mean-reversion and random-walk checks](../four-system-results.md#stat-arb)

## Original pair experiment

Can validation-selected spread parameters outperform a fixed z-score rule after costs? The engine estimates hedge weights on a formation period, checks cointegration, and uses inner validation to select parameters only for eligible spreads. Each outer test starts with fresh capital. The reference rule uses a 20-session lookback with entry at 2 and exit at 0.5 standard deviations. Engle–Granger supports the two-asset study and Johansen supports basket research. [Estimator](../../apps/engine/qresearch/cointegration.py) · [Walk-forward optimizer and backtest](../../apps/engine/qresearch/basket.py)

KO and PEP failed the 5% Engle–Granger eligibility threshold in all ten outer folds from January 4, 2021 through December 31, 2025. Formation p-values ranged from 0.217 to 0.939. Both the fixed and candidate accounts stayed in cash across 1,255 sessions. CAGR, maximum drawdown, turnover and execution cost were zero. Both Sharpe ratios are undefined because daily returns had zero variance. The cost reruns produced the same empty trading book. [Fold diagnostics](../../research/validation/results/folds.json) · [Research protocol and full results](../../research/validation/README.md)

## Run the study

Open **Research evidence → Cointegration statistical arbitrage → Open workbench**. Import or select the history, choose the formation, validation and test lengths, then run the saved configuration. The study preserves the screening decisions that explain an empty account.

For a local run, follow the [terminal setup](../../README.md#run-the-terminal). From the repository root, use the engine environment to verify the saved performance ledgers across all four systems.

```powershell
apps/engine/.venv/Scripts/python.exe research/performance/verify_results.py --metrics-only
```

The [reproduction guide](../../research/performance/REPRODUCE.md) lists the inputs and commands for `run_controls.py` and `run_spreads.py`. Rebuilding the historical runs requires the original private adjusted-close panel. The saved results can be checked without it.
