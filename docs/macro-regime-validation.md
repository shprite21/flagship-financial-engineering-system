# Macro and regime research validation

**6 December 2026.** The flagship now evaluates a fixed macro decision window and scores an observable next-session HMM forecast. The archived six-equity study produced a **0.247506** mean Brier score against **0.247136** for the training-frequency baseline. Lower is better. The difference was small, the paired interval crossed zero, and this sample gives no basis for promoting the HMM on downside prediction. [Measured result and source fingerprints](../research/validation/results/regime-forecast-score.json) · [Engineering goals](engine-roadmap.md)

## Run it in the terminal

1. Start the configured checkout with `.\start-flagship.ps1`. Open **Advanced research** and select **Run synthetic monthly release study**. Keep the default dates for the full example. [Local workbench](http://127.0.0.1:5273/?page=Advanced%20research)
2. In **Decision inspector**, choose **2024-02-27**, then **2024-02-28**. Observe the two visible vintages, the first numeric publication, the elapsed days and the closing-price execution convention. Enter a target risky exposure and submit. The eligibility hint, result, timestamp and number of attempts are recorded locally against the selected artifact and decision date.
3. Inspect **Sample coverage**, **Macro rule**, the two account summaries and their trade tables. Export the complete evidence. A change to either requested date, threshold, fee or release-age limit creates its own scenario. A final decision requires a following price bar.
4. To use authorized data, capture or select a saved **FRED** archive in **Inspect macroeconomic vintages** and a corresponding saved price history. Open **Backtest macro-conditioned exposure**. Set both decision dates for the fixed monthly protocol. Leaving both blank selects the earlier eligible-interval convention. The config, source identities, account and results travel together in the export. [Vintage capture and replay](macro-research.md)
5. For regime forecasts, select **Run HMM multi-strategy allocation** and a frozen multi-asset price history. Inspect **Next-session downside forecast** alongside filtered states, next-state probabilities, the static/dynamic budget comparison and fit diagnostics. Each score row identifies its origin, fit, outcome date and both probabilities.

[Desktop decision inspector](evidence/macro-regime/desktop.png) · [Mobile decision inspector](evidence/macro-regime/mobile.png)

## What counts as available

For the fixed protocol, the macro query runs at midnight UTC on each observed decision date. Its cutoff is the last completed calendar day in America/Chicago. A FRED interval is inclusive at both ends. Choose the two most recent visible reference periods, check that both are consecutive month-start labels and that the latest economic month has ended. A null value or missing month has its own reason. For a numeric pair, measure age both from the latest economic month-end and from its first archived numeric release. A revision changes the available value while the first release continues to age. Every requested observed decision remains in the sample. [Local rule](../apps/engine/qresearch/causal_signals.py) · [FRED real-time convention](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html)

For an eligible increase above the configured threshold, the rule selects defensive exposure. Every other case selects the same risky weight as the constant policy. Both accounts divide the risky target across the same assets, size whole shares using the decision close, and model fills at the next observed close with the same charges and funding checks. Cash or exposure can therefore differ from the desired percentage after rounding and price movement. The date convention is deliberately conservative, and the fixed monthly rule expects units suitable for the specified level difference.

### Executed synthetic release study

| Item | Default result |
| --- | ---: |
| Artificial instruments / archived release events | 2 / 7 |
| Decision bars, 1 February–15 May 2024 | 75 |
| Eligible / fallback decisions | 47 / 28 |
| Fallback reasons | 18 stale, 7 missing value, 3 missing calendar month |
| Wealth marks, including the final execution bar on 16 May | 76 |
| Starting modeled cash | USD 100,000 |
| Risk-on / defensive exposure and threshold | 80% / 40%, change above zero |
| Maximum age, commission and adverse slippage | 45 days, 2 bp and 3 bp per traded dollar |
| Constant-policy modeled net P&L | +USD 1,633.39 |
| Macro-policy modeled net P&L | +USD 1,384.87 |
| Macro minus constant | −USD 248.51 |

The artificial calendar uses weekdays, including exchange holidays. On 27 February the cutoff is 25 February, so the January value is 99 versus December's 100. On 28 February the 26 February revision to 103 first becomes eligible. The resulting 40% target can first affect fills on 29 February. The regression test changed that future revision to 81 and verified the earlier decision rows and wealth marks. Independent reconstruction from prices, accepted fill quantities, fees and cash reconciled both wealth series within USD 1e-7. An entirely unavailable one-decision sample returned the constant-policy path. [Teaching data](../apps/engine/qresearch/macro_example.py) · [Protocol regressions](../apps/engine/tests/test_macro_regime_protocol.py)

No real FRED series or private holdings were used in this increment. A saved FRED-shaped response exercised the real archive-reader path, including hash checking, fixed windows, delayed revisions and replay. A real macro allocation claim still needs a dated release archive and an eligible historical price/universe panel.

## A forecast with an observable outcome

At close $t$, the row vector $f_t$ contains the probabilities of the three states given the observed history. The fitted transition matrix $P$ advances them one session. The first model feature is the equal-weight mean log return across the selected assets. Its training mean $m$ and scale $s$ put a zero return at $z=-m/s$ in standardized units. State $j$ has a Gaussian marginal for this feature with mean $\mu_{j,0}$ and variance $\Sigma_{j,00}$. By the law of total probability, the forecast of a negative return is

$$
q_{t+1\mid t}=f_tP,\qquad
\widehat p_{t+1\mid t}=\sum_{j=1}^3 q_{t+1\mid t,j}\,
\Phi\!\left(\frac{-m/s-\mu_{j,0}}{\sqrt{\Sigma_{j,00}}}\right).
$$

The baseline is the frequency of strictly negative returns among complete feature rows of that same training window. A zero return is a nonevent. [Engine implementation](../apps/engine/qresearch/regimes.py)

Each origin uses its own fitted model even when the following observation initiates a refit. The last origin has no observed successor and receives no score. For an observed event $y\in\{0,1\}$, Brier loss is $(p-y)^2$. Both forecasts are scored on the same outcome dates. Latent state labels depend on the fitted model. Strategy P&L requires its own holdings, fills and cost ledger. [Training and account methodology](../research/validation/README.md) · [hmmlearn inference source](https://github.com/hmmlearn/hmmlearn/blob/main/src/hmmlearn/base.py)

**Worked two-state example.** Suppose today's probabilities are 75% and 25%. State 1 persists with 90% probability, and state 2 persists with 80%. Tomorrow's state-1 probability is $0.75(0.90)+0.25(0.20)=0.725$. If the two states give downside probabilities of 20% and 70%, tomorrow's downside probability is $0.725(0.20)+0.275(0.70)=0.3375$. A subsequently observed decline gives Brier loss $(1-0.3375)^2=0.43890625$. This hypothetical calculation illustrates why today's most likely state alone does not determine tomorrow's return forecast.

### Executed historical study

**Learning lab → Study hidden Markov forecasts** opens four dated examples from the historical study. The reference builder checks the price and study fingerprints, the chronology of all 1,255 outcomes and the original aggregate losses. It independently sums the states' contributions to the selected forecasts and recomputes both squared errors to absolute tolerance 1e−12. A new HMM run in **Advanced research** uses the stored fit and forecast rows in that result for the same exercise. Both paths keep the original fit across refits. [Learning workflow](learning-workstation.md#hidden-markov-forecasts) · [Reference builder](../research/validation/build_forecast_lesson.py)

The fixed panel holds KO, XOM, JPM, MSFT, JNJ and WMT. It uses 504 formation closes from 3 January 2019 to 31 December 2020, expanding training, a refit every 126 observations, at most 200 EM iterations and seed 42. The first 59 rows lack the complete 60-close feature set. The existing history and universe had already been examined for strategy allocation. This is a retrospective forecast evaluation conditional on that selection. The source contains retrospectively adjusted closes and was captured on 7 November 2026. [Protocol](../research/validation/protocol.json) · [Runner](../research/validation/score_regime_forecasts.py)

| Outcome dates | Observations | HMM Brier | Training-frequency Brier |
| --- | ---: | ---: | ---: |
| 2021 | 252 | 0.246244 | 0.244561 |
| 2022 | 251 | 0.249548 | 0.251604 |
| 2023 | 250 | 0.249746 | 0.249471 |
| 2024 | 252 | 0.245696 | 0.244905 |
| 2025 | 250 | 0.246309 | 0.245157 |
| **4 January 2021–31 December 2025** | **1,255** | **0.247506** | **0.247136** |

The baseline minus HMM loss was **−0.000370**, with a paired 95% circular-block bootstrap interval of **[−0.001949, +0.001160]**. The calculation uses 3,999 resamples of 20-session blocks and seed 1729. It conditions on the fitted forecast sequence and assumes approximately stable loss dependence. It does not account for selecting these surviving securities or reusing this historical panel. All ten fits met the engine's final absolute likelihood-change tolerance. hmmlearn emitted two small downward likelihood warnings, approximately −1.82e-5 at the 31 December 2021 refit and −1.24e-5 at the 8 July 2024 refit. These diagnostics are retained in the result. [Machine-readable findings](../research/validation/results/regime-forecast-score.json)

## Acceptance evidence

| Check | Observed outcome |
| --- | --- |
| Fixed sample, availability and ledger | 75 of 75 decision bars accounted for, zero early fills and exact earlier decisions under a changed future release. Independent whole-share reconstruction and missing-data cases passed. |
| HMM probability and score | On a separate seeded 340-close scenario, 140 paired next-session outcomes passed an independently coded transition and Gaussian CDF calculation within 1e-12. The baseline, score alignment, final unscored origin and refit-boundary checks passed. A later price perturbation preserved prior decisions. Permuting all three fitted state IDs preserved the named states and forecast probabilities within 1e-12 on another scenario. |
| Real data reproduction | The script verifies source identity, counts, environment and the hash of every origin, outcome date, fit ID and realized event. One fresh-process verification under four requested ambient numerical threads reproduced the annual/overall scores and interval endpoints within 1.03e-15 absolute difference against a 1e-12 tolerance. It took 4.25 seconds end to end on Windows x64, AMD64 Family 25 Model 97, Python 3.12.14. This was a single wall-clock observation. |
| Browser and job flow | Headless Chrome at 1440×960 and 390×844 exercised the actual React workbench, built stylesheet, FastAPI research routes and local persistence. An invalid final date produced a recoverable error. An incorrect submission, a hinted correction, reload and repeat preserved the dated history and assistance status. The phone inspector fit its viewport. A generated multi-asset history also ran the HMM action and displayed/exported all 140 scores. The synthetic macro export replayed exactly in a fresh process. These are automated workflow submissions. |
| Web verification | All 16 standalone quant tests and all 69 web tests passed. The 69 include the 16. TypeScript and the production Vinext/Sites build passed. |
| Focused Python verification | All 34 focused tests passed. They cover 31 macro, strategy-account and HMM cases plus three job-file tests for a transient Windows lock, an exhausted retry budget and an unrelated permission failure. |
| Gateway transport boundary | 38 of 41 gateway tests passed. Three existing HTTP tests received `EACCES` connecting to loopback. For the browser workflow the test harness carried actual requests to the ASGI app via local process pipes. A direct gateway TCP round trip was unavailable in this environment. |
| Wider engine suite | The final run recorded **542 passes, 7 failures and 0 fixture errors** across 549 tests. Four failures followed a Zig native-economy build error, two independent optimisation tests could not import CVXPY's `_cvxcore`, and Windows Application Control blocked the compiled C++ pricing reference in one test. All 25 research-project tests passed in a separate run. |

The first wider run returned 527 passes, 10 failures and eight setup errors. A transient Windows file-replacement failure interrupted a shared project fixture. The research writer now stages each update under a unique name, retries a short-lived sharing or access conflict for up to 150 ms, and preserves the prior complete file if replacement fails. On the final wider run, FastAPI test clients, including those in child processes, used a local pipe for worker wakeups. The seven outstanding numerical/toolchain tests are outside the macro and regime paths. The browser submissions demonstrate practice recording and provide no evidence of an individual learner's mastery.

## Reproduce

Install the checkout's dependencies as described in the [project README](../README.md). Run these commands from the repository root in PowerShell. Historical verification requires lawful access to the exact raw panel and matching manifest identified by the protocol. A new provider download can contain revisions. The offline teaching case runs without a provider account.

```powershell
$enginePython = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
Push-Location apps/engine
& $enginePython -m pytest tests/test_macro_regime_protocol.py tests/test_qresearch_macro.py tests/test_qresearch_strategies.py tests/test_research_workspace.py::test_job_record_replacement_preserves_last_complete_state
Pop-Location

Push-Location apps/web
node --test tests/quant.test.mjs
node --test 'tests/*.test.mjs'
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vinext/dist/cli.js build
node scripts/verify-macro-regime.mjs
Pop-Location

node --test 'apps/gateway/tests/*.test.mjs'
& $enginePython research/validation/score_regime_forecasts.py --prices 'C:/quant/paper/data/processed/adj_close.csv' --manifest 'C:/quant/paper/data/manifest.json' --verify research/validation/results/regime-forecast-score.json
```

The browser script uses an installed Playwright runtime and Chrome. When Playwright is outside the application, set `Q_PLAYWRIGHT_MODULE` to its installed module path. Each browser run isolates source data, artifacts and simulated accounts in a fresh verification directory and prints the path to the evidence JSON. From `apps/engine`, run `python -m qresearch.replay PATH_TO_EXPORTED_JSON` in the locked environment. Frozen older studies retain their stored results. Replay checks the recorded dependency and calculation-source fingerprints.

## Implementation locations

| Responsibility | Changed entry points |
| --- | --- |
| Release availability, window and comparison | [Macro archive](../apps/engine/qresearch/macro.py), [causal allocation](../apps/engine/qresearch/causal_signals.py), [offline study](../apps/engine/qresearch/macro_example.py), [registry](../apps/engine/qresearch/service.py) |
| Forecast and replay | [HMM model](../apps/engine/qresearch/regimes.py), [artifact verification](../apps/engine/qresearch/replay.py), [historical study](../research/validation/score_regime_forecasts.py) |
| Terminal workflow and learning | [Decision inspector](../apps/web/components/flagship/macro-decision-inspector.tsx), [form inputs](../apps/web/components/flagship/evidence-inputs.tsx), [workbench](../apps/web/components/flagship/evidence-workspace.tsx) |
| Research-job persistence | [Atomic write and bounded retry](../apps/engine/apps/research_api.py), [job-file contention tests](../apps/engine/tests/test_research_workspace.py) |
| Independent acceptance | [Numerical tests](../apps/engine/tests/test_macro_regime_protocol.py), [browser exercise](../apps/web/scripts/verify-macro-regime.mjs), [offline ASGI test transport](../apps/engine/scripts/workbench_test_transport.py) |
