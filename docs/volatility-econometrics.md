# Comparing conditional variance forecasts

Open **Evaluate volatility forecasts** in the advanced research workbench and select a frozen price history. The study compares a constant second moment, EWMA, ARCH(1) and GARCH(1,1) for one selected asset. Each row records the forecast date, the preceding close through which information was available, the four conditional variances and the subsequent squared log return. The default run estimates from 252 returns, re-estimates every 21 observations and evaluates the final 126 observations. [Engine](../apps/engine/qresearch/econometrics.py) · [Numerical and timing tests](../apps/engine/tests/test_econometrics.py)

## Empirical result

For Coca-Cola (KO), GARCH had the lowest average forecast loss across 1,255 sessions from January 4, 2021 through December 31, 2025. Its average QLIKE difference from EWMA was **−0.00955**, with a paired 95% HAC interval of **[−0.04791, +0.02881]**. The interval includes zero. This retrospective comparison provides limited evidence of improvement over EWMA.

| Data and evaluation | Constant | EWMA | ARCH(1) | GARCH(1,1) |
|---|---:|---:|---:|---:|
| KO adjusted-close history, 1,255 observed sessions | −8.08680 | −8.23011 | −8.15927 | −8.23966 |
| Seeded scenario, 126 synthetic weekday observations | −7.75472 | −7.68856 | −7.74390 | −7.74452 |

KO is the first member of the existing historical study's frozen six-asset universe. The 504-return initial formation window used closes from January 2, 2019 through December 31, 2020. Each forecast uses a zero conditional mean and a trailing calibration window. The measurements use revised historical adjusted closes. They do not measure previously available data vintages, investment returns or costs. The synthetic comparison uses the standard scenario generator and the default model settings. Its constant variance forecast had the smallest loss. Compare scores within a row because their scale depends on the return units. [Historical data protocol](../research/validation/protocol.json)

## Model and evaluation

Let $r_t=\log(S_t/S_{t-1})$, $y_t=r_t^2$ and $h_t$ be the one-step variance forecast available at $t-1$. The constant forecast $\bar y$ is the training-window mean of $y$. The EWMA filter is $h_{t+1}=\lambda h_t+(1-\lambda)y_t$ with $\lambda=.94$ by default. GARCH uses $h_{t+1}=\omega+\alpha y_t+\beta h_t$. ARCH fixes $\beta=0$. Variance targeting sets $\omega=(1-\alpha-\beta)\bar y$. Constraints enforce $\alpha,\beta\ge0$ and $\alpha+\beta\le.995$, giving a strictly positive intercept. When $\alpha=0$, different persistence estimates can produce the same constant forecast under this initialization. [ARCH project forecasting guide](https://arch.readthedocs.io/en/latest/univariate/forecasting.html)

At every refit, normalize squared returns by $\bar y$ and initialize the normalized filter at one. Minimize mean $\log h_t+y_t/h_t$, the Gaussian quasi-likelihood loss up to additive and multiplicative constants. Its parameter gradient follows by differentiating the variance recursion. Two deterministic starting points are tried for GARCH. Each accepted solution must converge inside the feasible region. Recompute all next-step forecasts from the fitted trailing history, restore variance units and hold parameters fixed until the next refit. A newly realized return updates the state only after its forecast has been recorded. Flat windows with an unmeasurable second moment produce a validation error.

The same loss scores every forecast out of sample. A smaller value indicates better performance against this noisy proxy under the specified zero-mean assumption. The paired interval fits an intercept to daily GARCH-minus-EWMA losses and uses a Bartlett HAC covariance with five lags, an asymptotic normal reference and at least 60 nonconstant differences. It conditions on the specifications, asset and sample. Multiple comparisons, repeated model selection and universe selection require additional controls.

## Diagnostics and seasonal forecasting

The first training window supplies separate ADF and KPSS level tests for log prices and log returns. ADF uses a unit-root null and AIC-selected augmentation. KPSS uses a constant-level stationarity null and automatic bandwidth. Its tabulated p-value bounds appear alongside their warnings. For KO log levels the ADF p-value was 0.1171 and KPSS p-value 0.0250. For log returns the ADF p-value was below $10^{-8}$ and KPSS exceeded the upper tabulated p-value of 0.10. The tests are diagnostics of this formation sample. [Statsmodels KPSS reference](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.kpss.html)

For an interpretable sequential variance-shift indicator, let $c>1$ be a proposed variance multiplier and $h_0$ be the fixed initial training second moment. Each observed close contributes $\ell_t=((1-1/c)y_t/h_0-\log c)/2$, the Gaussian log-likelihood ratio for variances $ch_0$ and $h_0$. The CUSUM reports $\max(0,C_{t-1}+\ell_t)$ after the target date's close and resets after crossing the threshold. The defaults are $c=2$ and threshold 8. The KO run recorded zero alarms against its initial window, which includes the 2020 shock. A different baseline changes the interpretation. Clustering violates the independent-Gaussian assumption and the threshold has no calibrated false-alarm probability here.

The separate **Validate ARIMA against a naive forecast** action accepts seasonal AR, differencing and MA orders of zero or one, and a period of 2–24 observations. Its default seasonal orders and period are zero. Seasonal runs include the forecast from the corresponding observation one cycle ago and a separate loss against it. Periods count observations in the supplied calendar. A fixed seasonal lag can move relative to a holiday or month-end. [Forecast implementation](../apps/engine/qresearch/modeling.py) · [Statsmodels ARIMA seasonal-order specification](https://www.statsmodels.org/stable/generated/statsmodels.tsa.arima.model.ARIMA.html)

## Reproduction

From the engine directory, run the following against the locked environment. The synthetic run needs no data access. The tests verify the likelihood gradient by central differences, KPSS and HAC by direct sums, ARCH recovery on a controlled process, changing return units, future-data perturbations, and a seasonal random walk against its exact one-step forecast.

~~~powershell
.\.venv\Scripts\python.exe -m pytest tests/test_econometrics.py tests/test_qresearch_modeling.py -q
.\.venv\Scripts\python.exe -c "import pandas as pd; from qresearch.history import ScenarioConfig,scenario; from qresearch.econometrics import VolatilityConfig,volatility_study; h=scenario(ScenarioConfig()); df=pd.DataFrame(h['results']['History']['observations']); print(volatility_study(VolatilityConfig(),h,df)['results']['Variance forecasts']['metrics'])"
~~~

To reproduce the historical row, run the following from the same directory after setting the local path of the original private snapshot. Only aggregate measurements are reported.

~~~powershell
$env:FLAGSHIP_VALIDATION_PANEL = 'C:/quant/paper/data/processed/adj_close.csv'
@'
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
from qresearch.econometrics import VolatilityConfig, volatility_study

protocol = json.loads(Path("../../research/validation/protocol.json").read_text())
panel = Path(os.environ["FLAGSHIP_VALIDATION_PANEL"])
assert hashlib.sha256(panel.read_bytes()).hexdigest() == protocol["snapshot_sha256"]
frame = pd.read_csv(panel, usecols=["date", "KO"])
frame = frame.loc[frame.date <= "2025-12-31"].tail(504 + 1255 + 1)
config = VolatilityConfig(formation=504, test_observations=1255, refit_every=21)
report = volatility_study(config, {"assets": ["KO"], "synthetic": False}, frame)
print(report["results"]["Variance forecasts"]["metrics"])
'@ | .\.venv\Scripts\python.exe -
~~~
