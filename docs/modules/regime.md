# Regime-Switching Trading System

[Flagship Financial Engineering System](../../README.md#four-system-research-results) · [Research review](../four-system-results.md#regime) · [Run the study](#run-the-study)

A three-state Gaussian hidden Markov model (HMM) allocates capital among momentum, mean reversion and statistical arbitrage. The strongest result came from changing how often the account trades. **Moving from daily decisions to every 21 sessions reduced turnover by 69% and raised net CAGR to 3.03%.**

## Historical performance

The comparison covers 1,255 sessions from January 2021 through December 2025. Each account starts with $100,000 and trades KO, XOM, JPM, MSFT, JNJ and WMT.

| Decision schedule | HMM Sharpe | Static Sharpe | HMM CAGR | Annual turnover |
| --- | ---: | ---: | ---: | ---: |
| Daily | −0.140 | −0.500 | −0.85% | 25.99× |
| Every 5 sessions | 0.120 | −0.374 | +0.47% | 17.65× |
| Every 21 sessions | **0.592** | **0.516** | **+3.03%** | **8.06×** |

![Historical equity curves and drawdowns by decision rule](../../research/performance/figures/regime-equity-drawdown.png)

Maximum drawdown improved from −11.99% to −6.87%. Static budgets also benefited from slower trading. The paired interval for the 21-session HMM's daily return advantage spans −0.67 to +1.32 basis points. At a common 5% volatility target, static budgets earned a higher Sharpe, 0.626 versus 0.571.

## How the allocation works

1. **Fit the states.** Start with 504 observations. Every 126 sessions, refit on the expanding history using training-only normalization.
2. **Filter the probabilities.** Multiply yesterday's state distribution by the transition matrix. Weight each predicted state by the likelihood of today's observation and normalize. This keeps future observations out of today's signal.
3. **Combine strategies.** Weight each state's strategy budgets by its filtered probability. Compare with equal budgets on the same schedule.
4. **Simulate execution.** Submit whole-share targets for the next eligible close. Charge 2 bp commission, 3 bp slippage and 3% annual borrow. Enforce cash and collateral constraints.

![Trading frequency, execution costs and turnover](../../research/performance/figures/regime-cost-turnover.png)

[Cadence experiment](../../research/performance/run_regime.py) · [Results by cost](../../research/performance/results/regime-v1/results.json) · [Independent strategy controls](../../research/performance/run_controls.py)

## Original daily benchmark

Does a three-state Gaussian hidden Markov model improve allocation across momentum, mean reversion and statistical arbitrage? The control assigns equal budgets to the same sleeves. The candidate fits on past observations, filters state probabilities forward and sends targets to the next eligible close. Both policies start with $100,000 and use the same cash, borrow, collateral and integer-share rules. [HMM implementation](../../apps/engine/qresearch/regimes.py) · [Account accounting](../../apps/engine/qresearch/equity_account.py)

| January 4, 2021 through December 31, 2025 | Static budgets | HMM allocation |
| --- | ---: | ---: |
| Net annualized Sharpe | −0.50 | −0.14 |
| Net CAGR | −2.21% | −0.85% |
| Maximum drawdown | −15.86% | −11.99% |
| Annual traded notional / equity | 26.96× | 25.99× |

The HMM lost money over 1,255 sessions. At 0, 5 and 10 bp one-way costs, rerunning the HMM and account produced Sharpe of +0.12, −0.14 and −0.39. Short borrow stayed at 3% per year. The paired 97.5% bootstrap interval for the 5 bp Sharpe improvement was −0.15 to +0.86. These results leave the allocation edge unconfirmed. The six surviving stocks and revised price history limit generalization. [Protocol, cost sensitivity and reproduction](../../research/validation/README.md) · [Dated ledger](../../research/validation/results/daily.csv)

## Run the study

Open **Research evidence → Regime-switching trading → Open workbench**. Select or import a multi-asset history and run the HMM allocation. The study records refit dates, convergence, regime attribution and both account paths. [Numerical tests](../../apps/engine/tests/test_qresearch_strategies.py)

For a local run, follow the [terminal setup](../../README.md#run-the-terminal). From the repository root, use the engine environment to verify the saved performance ledgers across all four systems.

```powershell
apps/engine/.venv/Scripts/python.exe research/performance/verify_results.py --metrics-only
```

The [reproduction guide](../../research/performance/REPRODUCE.md) lists the inputs and commands for `run_regime.py` and `run_controls.py`. Rebuilding the historical runs requires the original private adjusted-close panel. The saved results can be checked without it.
