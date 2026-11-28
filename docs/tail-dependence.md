# Joint downside risk on a six-equity basket

At the December 31, 2025 close, modeled one-session 99% Expected Shortfall was **2.08%** under Gaussian dependence and **2.53%** under Student-t dependence. Both models held the same KO, XOM, JPM, MSFT, JNJ and WMT basket, started at equal dollar weights and drew from the same observed marginal returns. The comparison isolates how pairing extreme individual returns affects portfolio loss. It uses the existing historical study's selected surviving universe. [Source protocol](../research/validation/protocol.json)

## Estimated one-session loss

| Scenario | Gaussian VaR | Gaussian ES | Student-t VaR | Student-t ES |
|---|---:|---:|---:|---:|
| Baseline | 1.65% | 2.08% | 1.85% | 2.53% |
| 1.5× volatility | 2.49% | 3.13% | 2.80% | 3.79% |
| Correlation stress | 2.35% | 3.03% | 2.54% | 3.46% |
| Liquidation at 50 bp | 2.14% | 2.57% | 2.34% | 3.02% |
| Combined | 4.00% | 5.01% | 4.30% | 5.64% |

The model fits the 504 returns ending on the as-of close. Midrank normal scores estimate the common latent correlation matrix $R$. For each of 20,000 paths, transform correlated standard normals to uniforms with the normal CDF. The alternative divides the same normal vector by one common independent $\sqrt{\chi^2_4/4}$ and transforms each component through the $t_4$ CDF. Map each uniform through its asset's empirical inverse CDF. The shared radial shock permits jointly extreme ranks while leaving the two models' theoretical marginal distributions identical. Finite simulations can use different marginal frequencies. Each asset's sampled return is bounded by its own training extremes before applying stress. [Copula reference](https://www.statsmodels.org/stable/generated/statsmodels.distributions.copula.api.StudentTCopula.html) · [Implementation](../apps/engine/qresearch/tail_dependence.py)

Volatility stress multiplies each sampled log-return deviation from its formation mean by 1.5. Correlation stress uses $0.65R+0.35\mathbf{11}^\top$. Liquidation applies a 50 bp haircut to the hypothetical closing value of every position. This haircut is a scenario input. Volume, spreads and market impact were unobserved. Losses are fractions of starting NAV. The shared risk engine integrates the empirical upper tail for ES. A single Monte Carlo run has sampling noise, including about 200 observations' worth of tail mass at 99%. The difference between models is conditional on the chosen Student-t degrees of freedom.

## Observed history and lead–lag frequencies

| Close-to-close window | Closes observed | Buy-and-hold return | Peak-to-trough drawdown | Worst observed one-session return |
|---|---:|---:|---:|---:|
| Sep 15 through Dec 31, 2008 | Unavailable | — | — | — |
| Feb 19 through Mar 23, 2020 | 24 | −30.29% | −30.29% | −9.39% |
| Jan 3 through Dec 30, 2022 | 251 | +9.00% | −12.00% | −3.79% |

The stored panel begins January 4, 2010. Each covered window starts with equal dollar weights at its first close and holds those adjusted-price exposures until the last close. Date counts describe the supplied common-session panel. The calculation does not independently establish complete calendars, period-start investability, current holdings or transaction costs.

At each close, an asset is flagged when its return falls strictly below its own 10th percentile from the previous 60 observed returns. In the most recent 504 sessions, KO triggered 57 times. XOM triggered on 8 of those same dates (14.04%) and on 7 of the 57 eligible next dates (12.28%). The table in the workbench retains both denominators for every ordered asset pair. These conditional frequencies depend on the finite thresholds and sample. They do not estimate an asymptotic tail coefficient or establish a predictive edge.

## Reproduce

Open **Stress joint downside risk** in the research workbench, select the frozen panel and choose an observed as-of date. The same history and configuration can be replayed from an exported result. The saved measurements include all 30 ordered pair counts, ten simulated risk scenarios, the latent correlation matrix and source and data fingerprints. To verify them, use the original private adjusted-close CSV and run the following from the engine directory. [Measurement record](evidence/tail-dependence.json)

~~~powershell
$env:FLAGSHIP_VALIDATION_PANEL = 'C:/quant/paper/data/processed/adj_close.csv'
@'
import hashlib
import json
import os
from pathlib import Path
import pandas as pd
from threadpoolctl import threadpool_limits
from qresearch.tail_dependence import TailConfig, tail_study

protocol = json.loads(Path("../../research/validation/protocol.json").read_text())
panel = Path(os.environ["FLAGSHIP_VALIDATION_PANEL"])
assert hashlib.sha256(panel.read_bytes()).hexdigest() == protocol["snapshot_sha256"]
assets = protocol["regime"]["assets"]
frame = pd.read_csv(panel, usecols=["date", *assets])
with threadpool_limits(1):
    report = tail_study(TailConfig(as_of="2025-12-31"), {"assets": assets, "synthetic": False}, frame)
tables = report["results"]["Tail dependence"]
saved = json.loads(Path("../../docs/evidence/tail-dependence.json").read_text())
assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == h for p, h in saved["source_sha256"].items())
assert tables == saved["results"]
print(tables["simulations"], tables["historical_windows"], tables["observed_coexceedances"][0])
'@ | .\.venv\Scripts\python.exe -
.\.venv\Scripts\python.exe -m pytest tests/test_tail_dependence.py -q
~~~

Five tests cover marginal support, joint tail behavior, cost accounting, future-data perturbation, lag alignment, window accounting and exact registry replay. [Validation tests](../apps/engine/tests/test_tail_dependence.py)
