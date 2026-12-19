# Multi-Asset Risk Simulation

[Flagship Financial Engineering System](../../README.md#four-system-research-results) · [Research review](../four-system-results.md#risk) · [Run the study](#run-the-study)

This system asks two questions about portfolio losses. How often does the loss exceed the forecast threshold? When it does, how severe is it? **Filtered historical simulation reduced 95% quantile loss by 13.8%** against Gaussian Monte Carlo over 1,508 daily forecasts.

## Forecast validation

The comparison uses an equal-dollar portfolio of MSFT, JPM, XOM, JNJ and PG from January 2020 through December 2025. Each forecast uses 252 preceding sessions and 10,000 draws.

| Metric | Gaussian Monte Carlo | Filtered historical simulation |
| --- | ---: | ---: |
| 95% VaR breaches | 75 | 74 |
| 95% quantile loss, lower is better | 0.001416 | **0.001220** |
| Mean realized loss on 95% breach days per $100,000 | $2,461 | $2,341 |
| Mean forecast ES on those dates | $1,779 | $2,282 |
| 99% VaR breaches, 15.08 expected | 38 | **17** |

![Comparison of tail forecast calibration across risk models](../../research/performance/figures/risk-calibration.png)

Each model has its own breach dates. On matched sessions, the 95% joint VaR and ES score difference was −0.275 with an adjusted interval of −0.824 to −0.022. The 99% comparison was sensitive to bootstrap block length. A separate 2026 industry portfolio study found worse joint scoring despite closer coverage. [Sensitivity analysis](../../research/performance/results/score-sensitivity-v1/results.json) · [Industry comparison](../four-system-results.md#risk)

## Mathematical methodology

1. **Generate dependent shocks.** The Gaussian model estimates covariance from trailing observations. A Cholesky factor transforms independent normal draws into correlated asset shocks.
2. **Model changing volatility.** Filtered history scales each return by a volatility estimate based on earlier observations, using exponential decay of 0.94. Resampling entire residual vectors preserves same-day dependence between assets.
3. **Measure the tail.** For positive losses, 95% value at risk is the 95th percentile. Expected shortfall estimates the mean loss in the worst 5% of outcomes.
4. **Score the next session.** Record the forecast before observing the next loss. Check breach frequency, clustering and severity. Quantile loss penalizes misses according to their size and direction.

[Forecast models](../../apps/engine/qresearch/tail_forecasts.py) · [Rolling evaluation](../../research/performance/run_risk.py) · [Eight-model results](../../research/performance/results/risk-v1/results.json)

## Baseline and stress scenarios

How well does a trailing covariance model forecast the frequency and size of portfolio losses? The historical study forecasts one-day 95% VaR and expected shortfall on an equal-dollar $100,000 book of MSFT, JPM, XOM, JNJ and PG. Each forecast uses the previous 252 observed sessions and 10,000 simulated correlated returns. [Monte Carlo engine](../../apps/engine/qresearch/risk_simulation.py) · [Study runner](../../research/execution/measure_models.py)

From January 2, 2020 through December 31, 2025, **75 of 1,508 sessions (4.97%)** breached 95% VaR. Breach-day losses averaged **$2,461**, against mean forecast ES of **$1,779** on those dates. The observed breach rate was close to the target, while the mean loss in the tail exceeded the estimate. These are daily risk forecasts for a fixed surviving universe. A separate 21-session projection put 95% VaR at $4,561 under fitted covariance and $9,953 under doubled volatility. [Stress scenarios, inference and assumptions](../../research/execution/README.md) · [Full measurements](../../research/execution/model-results.json)

## Run the study

Open **Research evidence → Multi-asset risk simulation → Open workbench**. Select a saved history, enter exposures or reuse a saved constrained minimum-variance allocation, then compare baseline and stressed loss distributions. The same workbench offers a constrained efficient frontier and one-step ARIMA forecasting with a last-observation baseline. [Optimization and forecasting implementation](../../apps/engine/qresearch/modeling.py)

For a local run, follow the [terminal setup](../../README.md#run-the-terminal). From the repository root, use the engine environment to verify the saved performance ledgers across all four systems.

```powershell
apps/engine/.venv/Scripts/python.exe research/performance/verify_results.py --metrics-only
```

The [reproduction guide](../../research/performance/REPRODUCE.md) lists the inputs and commands for `run_risk.py` and `run_score_sensitivity.py`. Rebuilding the historical runs requires the original private adjusted-close panel. The saved results can be checked without it.
