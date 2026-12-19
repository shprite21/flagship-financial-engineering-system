# Multi-asset downside risk: filtered historical simulation

The original FES five-stock study showed nearly nominal 95% VaR breach frequency, but losses on breach days exceeded the model's ES. Its private adjusted-close panel ends in 2025 and is not used here. This independent study uses a fixed equal-dollar book of five value-weighted US industry portfolios from the [Kenneth R. French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html). These are not the five stocks from the original study. The 2026 dates are beyond its cutoff, but this is still a revised-vintage historical study, not prospective testing.

## Result: candidate not promoted

On 209 observations from **January 2 to October 30, 2026**, filtered historical simulation (FHS .94) brought the 95% VaR breach rate closer to its 5% target, but worsened the primary joint VaR/ES score. Its FZ0 difference versus control was **+0.0423** (lower is better); descriptive paired 95% intervals were **[−0.054, +0.142]** with 5-session blocks and **[−0.046, +0.142]** with 20-session blocks. The later sample does not establish a joint forecasting improvement.

| Model | 2020–25 VaR breaches | 2020–25 FZ0 change | 2026 VaR breaches | 2026 FZ0 change |
|---|---:|---:|---:|---:|
| 252-session Gaussian control | 82 / 1,508 (5.44%) | Reference | 6 / 209 (2.87%) | Reference |
| **FHS .94 (registered candidate)** | 72 / 1,508 (4.77%) | −0.3050 | 11 / 209 (5.26%) | +0.0423 |
| Gaussian, same .94 filter | 80 / 1,508 (5.31%) | −0.2916 | 10 / 209 (4.78%) | −0.0115 |
| FHS .90 sensitivity | 73 / 1,508 (4.84%) | −0.3312 | 8 / 209 (3.83%) | +0.0413 |
| FHS .97 sensitivity | 79 / 1,508 (5.24%) | −0.2550 | 12 / 209 (5.74%) | +0.0446 |

In 2020–25, the control averaged $2,682 loss against $1,948 predicted ES on its own breach days. FHS .94 averaged $2,516 against $2,461. In 2026, the candidate's breach-day ES averaged $1,883 against $1,398 realized, and its ES identification residual was +$316 versus +$214 for the control. Breach-day summaries use each model's own exceedances; the FZ0 comparison uses the same dates. The same-filter Gaussian is an exploratory comparator; its 2026 block intervals also cross zero. Do not select it or a sensitivity arm from these results.

These are one-session forecast diagnostics, not 21-session stress projections or trading performance. The short later sample has only 6–12 breaches per model. Neither closer VaR coverage nor a favorable earlier FZ0 score establishes better conditional tail risk out of sample.

## Reproduce

The [frozen protocol](PROTOCOL.md) defines the chronological window, registration, FZ0 and calibration moments. The runner reuses the engine's covariance and empirical tail functions. The [score reference](https://public.econ.duke.edu/~ap172/Patton_Ziegel_Chen_JoE_2019.pdf) uses the lower-tail return form; this harness expresses it on upper-tail losses.

1. Download the [official daily ZIP](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/5_Industry_Portfolios_daily_CSV.zip). The measured archive uses the October 2026 CRSP vintage; [observed-summary.json](observed-summary.json) records the exact SHA-256. New vintages may revise earlier returns. The raw archive is not published here.
2. From the repository root, with the engine's Python environment active:

```sh
python -B -m unittest discover -v -s research/engine-improvements/risk
python -B research/engine-improvements/risk/run.py --panel /path/to/5_Industry_Portfolios_daily_CSV.zip --out /path/to/new-risk-summary.json
```

The six tests cover time isolation, the after-observation EWMA update, engine control equivalence, hand-checked proper-score and calibration behavior, input validation and block resampling. The measured run and tests exited zero on Linux (runtime versions in the artifact; OpenBLAS threads set to one). Existing risk models, portfolio settings, accounts and defaults are unchanged.
