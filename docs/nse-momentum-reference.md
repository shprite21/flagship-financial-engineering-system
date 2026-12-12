# NSE cash momentum reference study

FES rejected this candidate for paper trading. At three times the assumed trading costs, its development return fell to **−6.97%**. The original mandate requires it to stay positive. The reserved 248-session period returned **+11.44%** after ordinary modeled costs against **+11.19%** for Nifty BeES. The local **Research projects** workspace retains the hypothesis, frozen dataset, development trial, validation and rejection under **NSE cash momentum reference, 2021–2025**. [Protocol](../research/validation/nse-momentum/protocol.json) · [All measured results](../research/validation/nse-momentum/result.json)

## Population and inputs

The original reserved-period reveal was recorded on December 6, 2026 at 13:22:31 UTC. Checking the local FES journal up to that event found **0 of 248** reserved sessions previously exposed through matching project records. Outside research history remains unknown. [Dated holdout disclosure](../research/validation/nse-momentum/holdout-audit.json) · [How FES determines prior exposure](single-strategy-lifecycle.md#prior-holdout-exposure)

The selection rule took the first ten securities in the printed order of the December 15, 2020 Nifty constituent report. All ten were retained. Index inclusion was a liquidity proxy at formation. This fixed cohort omits subsequent entrants. Historical ISINs identify the securities at formation and require revalidation for prospective use. [Dated constituent report](https://taurusmutualfund.com/sites/default/files/2020-12/nifty-index-constituent-as-on-15_12_2020.pdf) · [Symbols and formation ISINs](../research/validation/nse-momentum/protocol.json)

The panel spans January 1, 2021 through December 31, 2025, with 1,236 aligned vendor-observed sessions for each equity and its ETF benchmark. The historical alternative was Yahoo daily NSE data because an authorized FYERS session was unavailable. FES scaled OHLC by adjusted close divided by close. Vendor revisions, completeness of exchange sessions and actual executable liquidity remain unverified. The study receives **Partially verified**. Raw prices remain private. [Source identities and capture receipts](../research/validation/nse-momentum/sources.json)

The original download contained an entirely empty ETF observation for October 24, 2025. Before calculating strategy returns, FES rejected that input. The corrected panel uses the NSE closing file for the same date, instrument and series. On October 23 and 27 both sources agreed on the closing price to half a paisa and on exact traded quantity. The vendor reported adjustment factors of one on both days and no ETF split or dividend events. The original missing row and all three exchange file hashes are preserved. [NSE historical reports](https://www.nseindia.in/static/resources/historical-reports-capital-market-daily-monthly-archives) · [Recorded source amendment](../research/validation/nse-momentum/sources.json)

## Results and decision

The ₹100,000 long-only mandate used 63-session own-price momentum, inverse-volatility sizing, a 10% volatility target, a 20% single-name cap and daily rebalancing. It allowed 10 bp commission and 5 bp slippage per side. These are configurable assumptions. The historical engine uses lagged fractional weights. The internal paper contract uses next-open whole shares, settled cash and a prior-volume limit.

| Comparison | Sample | Net result | Risk |
| --- | --- | ---: | --- |
| Development after warmup | 862 sessions from the 988-session development partition | +22.69% vs +56.07% for the ETF | Sharpe 0.62, maximum drawdown −20.53% |
| Walk-forward validation | 11 complete windows, 736 returns in the validation metrics | +21.01% | Sharpe 0.68, maximum drawdown −14.25% |
| Reserved historical segment | January 2–December 31, 2025, 248 sessions | +11.44% vs +11.19% for the ETF | Sharpe 1.16, maximum drawdown −6.22% |

The cost-stress engine runs the full development partition, including warmup. Its ordinary, doubled and tripled cost returns were **+28.09%, +9.17% and −6.97%**. The post-warmup development figure above starts later. Strategy Survival returned one pass, fourteen warnings and three unavailable layers. The original cost gate blocked promotion. The study has zero prospective observations and fills. [Run, gate and layer details](../research/validation/nse-momentum/result.json)

## Operational acceptance

| Requested steps | Evidence for the reference strategy | Status |
| --- | --- | --- |
| 1–2. Configure an entitled provider and authenticate | The backend accepts dedicated FYERS data credentials. No authenticated FYERS session was available for this run. | External acceptance open |
| 3–4. Retrieve, validate and version historical observations | The private source archive covers ten equities and their ETF. Checksums and the NSE repair receipt identify the exact input. | Observed using the declared historical alternative |
| 5–9. Select momentum and configure signal, sizing, execution and risk | The frozen research specification sets the 63-session signal, inverse-volatility weights, costs, exposure limits and drawdown limit. | Recorded |
| 10–12. Backtest, run Strategy Survival and evaluate | Development, chronological folds, cost stress and reserved outcomes are saved. The original mandate rejected the candidate. | Completed with rejection |
| 13–16. Freeze for deployment, assign capital and connect the publisher | The immutable research version remains inspectable. The candidate failed promotion and has no funded paper deployment. | Promotion gate closed |
| 17–21. Receive eligible bars, decide, fill, update accounts and persist events | A ten-name fixture exercised the publisher and paper service. There are zero provider-backed forward decisions or fills for this strategy. | Fixture verified, prospective acceptance open |
| 22–24. Restart, recover and compare expected with observed results | Restart and deduplication were checked with deterministic inputs. A forward comparison requires actual observations after activation. | Fixture verified, forward comparison open |
| 25. Export combined evidence | The historical project, validation, risk and membership results are exportable. The reference strategy has no forward account ledger to include. | Historical export verified |

[Acceptance workflow](unified-implementation-prompt.md#29-mandatory-end-to-end-acceptance-workflow) · [Paper publisher and recovery](paper-trading.md) · [Publisher-to-account tests](../apps/engine/tests/test_fyers_daily_feed.py)

## Historical decision parity

The original Survival archive contains three look-ahead checks. It reran the strategy on data ending December 28, 2022, August 4, 2023 and April 22, 2024. At each cutoff the maximum difference in earlier target weights was zero. The integrity layer retained its overall warning. Open **Research projects → Integrity boundaries** to inspect the individual comparisons. [Original validation archive inside the local project export](../outputs/verification/nse-momentum/research-project.zip)

The paper strategy adapter reproduced all **8,620 archived target weights exactly** across the 862 post-warmup development sessions. At each date the adapter received only the prefix of the original adjusted price series through that date. The strategy targeted cash on 19 dates. The test used the original data receipt timestamps and never published these retrospective prices to a feed.

The historical backtest represents positions as fractional weights. To check the conversion into orders, an independent calculation applied the archived weights to two ₹100,000 accounts per date, one entirely in cash and one half invested subject to whole-share rounding. The paper order generator matched the side, quantity and symbol ordering in all **1,724 account comparisons**, comprising 10,168 buy and 3,387 sell intentions. The accounts reset at every date. They demonstrate decision parity for matching units and costs. Executable raw prices, dividends, settlement, fills, missed signals and realized P&L still require prospective evidence. [Comparison results and ledger fingerprint](../research/validation/nse-momentum/parity.json) · [Independent projection](../research/validation/nse-momentum/parity.py)

## Risk at the development cutoff

On January 1, 2025, the saved strategy targeted zero shares of every equity. Its ₹100,000 cash scenario had zero simulated market loss. An equal-weight investment in the same ten names had a 20-session 95% value at risk of ₹6,090 and expected shortfall of ₹7,799. Doubling volatility increased those losses to ₹12,109 and ₹15,247. These are Gaussian model scenarios calibrated on the 252 preceding daily returns. Each scenario used 10,000 paths and the same random shocks. An independent ordering of terminal losses verified VaR and the average of the worst 500 outcomes. Both exports replayed exactly. [Scenario results and saved artifact IDs](../research/validation/nse-momentum/risk.json) · [Risk verification script](../research/validation/nse-momentum/risk.py)

The risk action grades its fixed ten-name calibration input **Insufficient historical coverage** for universe-wide inference. The historical project’s **Partially verified** grade applies to the dated cohort and its price sources. Both the chosen cohort and the hypothetical equal-weight exposure are recorded with the scenario results.

## Replay

The September–December 2026 exchange audit follows the original ten tickers and benchmark into a later window. It verifies their current ISINs, official closing prices, security-specific closing times and an ex-dividend event. The terminal displays three dated sessions under **Research evidence**. [NSE session and price audit](nse-session-audit.md)

The private project export includes the dataset, development weights, return series, validation archive and reserved-period evidence. Fresh-process replay verified the development trial, the holdout and Strategy Survival. It uses relative tolerance 1e−12 for weights and returns, and absolute tolerance 1e−8 for NAV. FES fingerprints the paper-account code alongside its research calculations. The study predates the correction to split handling for unfilled first purchases. Its locally retained engine files were matched byte for byte against the frozen study source, and replay was checked again from that directory. [Replay implementation](../apps/engine/research/projects/replay.py)

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
$export = (Resolve-Path 'outputs/verification/nse-momentum/research-project.zip').Path
Push-Location 'outputs/verification/nse-momentum/replay-engine/8b2eb97936f3b05d89181b6feeb3328db1956676d5dd4be99bfcceeb2bc8d616'
& $py -m research.projects.replay $export
Pop-Location
```

The capture script checks cached source files and receipts. A fresh download can contain later vendor revisions. Use a separate private directory for a new acquisition. With the FES engine stopped, the study command uses its local project store and persists the stage IDs. Rerunning with the same output reopens the same trial and holdout. The first invocation of a new study exposes the reserved outcome once after development and validation.

```powershell
$panel = '.data/flagship/reference-inputs/nse-momentum-2021-2025'
& $py research/validation/nse-momentum/capture.py $panel
& $py research/validation/nse-momentum/run.py --archive $panel --store .data/flagship --output outputs/verification/nse-momentum
& $py research/validation/nse-momentum/risk.py --archive $panel --study outputs/verification/nse-momentum --store .data/flagship
& $py research/validation/nse-momentum/parity.py --archive $panel --study outputs/verification/nse-momentum
```

## Workstation measurements

| Operation | Input | Median elapsed time |
| --- | --- | ---: |
| Read frozen sources | 11 local series, 1,236 sessions | 72.4 ms |
| Compute one paper strategy decision | 10 equities, 253 bars each, timing fixture | 25.2 ms |
| Simulate four risk scenarios | 10,000 paths per scenario, 20 sessions | 126.6 ms |
| Search the local experiment registry | Eight artifacts | 34.5 ms |
| Read the authenticated evidence catalog | In-process application request | 24.2 ms |

Each median uses five measured runs after one warmup on Windows with Python 3.12.14 and one BLAS thread. The source files were already on disk. The catalog measurement excludes the gateway and browser. Browser timings for opening a saved result are recorded separately. [Raw timings and environment](../research/validation/nse-momentum/benchmark.json) · [Benchmark runner](../research/validation/nse-momentum/benchmark.py)
