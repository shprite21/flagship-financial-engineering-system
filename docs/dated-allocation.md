# Dated allocation and survivorship research

On 44 historical decisions in the Dow energy sleeve, the combined payroll and price-regime rule lost less than constant exposure in all three test windows. Its estimated mean daily advantage at ordinary costs was 9.56 basis points. The paired 95% interval using four-session blocks ran from −7.50 to +27.72 basis points. This sample gives insufficient evidence to promote the rule. Every window, including the losses, is in the [result tables](../research/validation/dated-allocation/result.json).

## Historical result

| Independent cash account window in 2020 | Decisions | Static net return | Combined net return | Combined minus static | Difference at doubled costs |
| --- | ---: | ---: | ---: | ---: | ---: |
| August 26–September 4 | 7 | −2.24% | −1.56% | +0.68 pp | +0.69 pp |
| September 8–30 | 16 | −8.12% | −5.47% | +2.65 pp | +2.64 pp |
| October 1–30 | 21 | −1.87% | −0.89% | +0.98 pp | +1.00 pp |

The policy starts each window with USD 100,000. It allocates 80% equally among eligible securities, or 40% under the defensive rule. Macro turns defensive when the latest published monthly payroll gain is below 1,000,000 jobs. The regime indicator is the mean trailing five-session price return of eligible names. A negative value turns it defensive. The combined policy uses either trigger. The earlier HMM exercise evaluated a different hypothesis. Sizing, thresholds, gross exposure and costs can be varied independently in the terminal. Such changes are additional trials. [Frozen protocol](../research/validation/dated-allocation/protocol.json)

The account sizes whole shares after the decision close for the following session's close. It charges 2 bp commission and 3 bp adverse slippage, then repeats with both doubled. The last close marks positions. Turnover is total executed notional divided by initial wealth. Bootstrap draws resample paired daily differences within each fold, preserving the length of each account. With two-session blocks the ordinary-cost interval was −8.74 to +29.10 bp. These intervals condition on one event-selected pandemic episode, a small sector and a previously available historical panel. The reduced exposure itself can explain better results in a falling market.

## Hand checks and data quality

* The July 2020 payroll gain appeared as 1.763 million on August 7. On September 4 at 12:30 UTC, BLS revised July to 1.734 million and reported August at 1.371 million. The October 2 release revised August to 1.489 million and reported September at 0.661 million. Only the October release moved the latest gain below the study threshold. The hand check uses the establishment survey, which was outside the household-table correction in the September reissue. [August release](https://www.bls.gov/news.release/archives/empsit_08072020.htm) · [September release](https://www.bls.gov/news.release/archives/empsit_09042020.htm) · [October release](https://www.bls.gov/news.release/archives/empsit_10022020.htm)
* Exxon Mobil and Chevron appeared in the July 31 Dow constituent listing. S&P announced Exxon's deletion on August 24, effective before the August 31 open. The August 28 decision therefore targets Chevron alone for August 31. Exxon remained a listed company and could be sold. The snapshot uses a conservative availability cutoff after the announcement day. The bounded universe covers this sector and episode. [July issue, constituent table](https://www.americaninvestment.com/wp-content/uploads/2020/08/IG20200731.pdf) · [Index announcement](https://press.spglobal.com/2020-08-24-Salesforce-com-Amgen-and-Honeywell-International-Set-to-Join-Dow-Jones-Industrial-Average) · [Exchange calendar](https://ir.theice.com/press/news-details/2018/NYSE-Group-Announces-2019-2020-and-2021-Holiday-and-Early-Closings-Calendar/default.aspx)
* ALFRED supplied monthly payroll levels for April through September as recorded on each of the three release dates. Subtracting consecutive levels within each vintage reproduced all nine BLS changes exactly. Unpublished cells stayed blank. The archive was collected after the study as a cross-check. The BLS releases establish the intraday publication times. [ALFRED vintage download](https://alfred.stlouisfed.org/series/downloaddata?seid=PAYEMS) · [Capture receipt](../research/validation/dated-allocation/alfred-receipt.json) · [BLS levels by vintage](../research/validation/dated-allocation/payroll-vintages.csv)
* The runner verifies the private Yahoo manifest and both raw responses, USD units, exchange, session dates, positive closes and absence of vendor-reported corporate actions within the panel. Prices were retrieved in November 2026. Their contemporary revisions, market depth and executable closing size remain unknown. The study therefore receives **Partially verified**. [Source register](../research/validation/dated-allocation/sources.json)

## Reproduce and inspect

Run from the FES root in PowerShell. The historical command expects the existing private snapshot identified by the protocol. It prints the dataset and result IDs, adds both to the local FES library and writes a complete private export. A different archive fails the source check.

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
& $py research/validation/dated-allocation/verify_payroll.py
& $py research/validation/dated-allocation/run.py --prices 'C:/quant/paper/data' --verify --export outputs/verification/dated-allocation/complete.json
Push-Location apps/engine
& $py -m qresearch.replay '../../outputs/verification/dated-allocation/complete.json'
Pop-Location
.\start-flagship.ps1
```

Open **Advanced research → Compare dated Dow energy policies**. Select **Dow energy · dated payroll study** and run. Inspect **Policy comparisons**, **Decision coverage**, **Data integrity** and **Paired uncertainty**. Use the result table selector for membership, trades, cash, positions, costs and closing wealth. An incompatible dataset produces a recoverable selection error. **Export complete evidence** includes inputs and component settings.

Use **Record a research plan** before running a quantitative action to attach a hypothesis, baseline, family, fold, data-rights statement and optional parent result. **Artifact library → Experiment index** finds matching runs and opens their saved results or failure reasons. A completed computation can have an inconclusive finding. For the dated study, the finding uses the combined-minus-static ordinary-cost interval with four-session blocks. Legacy records display any missing plan fields as unrecorded. The index also includes quantitative results imported directly into the local registry.

The historical comparator took a median of 79.7 ms for 24 trials on 52 sessions and two securities. The five-seed, 2,000-issuer survivorship experiment took 59.9 ms. These are in-process measurements on this Windows workstation after one warmup, excluding acquisition, storage and rendering. [Five timings per action, environment and per-seed results](../research/validation/dated-allocation/benchmark.json)

### Membership and bias laboratory

**Reconstruct dated universe membership** accepts a coverage description, persistent security IDs, formation times and versioned events through the full JSON specification. Each event has a stable event ID, instrument ID, symbol, state, effective instant, availability instant and source. Reuse the event ID for a correction and advance its availability. The engine first selects the newest visible revision of each event, then applies its effective time. An unknown instrument state is excluded. A delisting without documented proceeds produces an unvalued exit. This action can examine securities without complete prices. The same events can be supplied as `membership_events` to **Normalize a multi-asset market panel**. Legacy fixed-universe allocation and forecast actions reject panels with changing or unknown membership.

**Run survivorship bias laboratory** defaults to 2,000 securities, five years of monthly returns and five seeds. The three portfolios see the same draws. Half the issuers enter at inception and the rest enter over the investment horizon. Each active issuer can fail and lose its full position. The third portfolio selects the largest quarter of final survivors by simulated terminal capitalization. The return law is common to all issuers. Its drift and volatility are monthly-scaled log-shock parameters before default. Equal weighting assumes frictionless monthly rebalancing. Change the failure rate to zero to remove the direct effect of default. The final-index selection can still produce distortion by conditioning on terminal size. The first-month exercise records actual submitted answers, time and hint use in this browser.

### Nifty 50 reconstitution in March 2021

The archived December 15, 2020 roster and the same day's NSE cash-market symbol file identify the opening 50 securities by ISIN. On February 23, 2021, NSE Indices announced that Tata Consumer Products would replace GAIL effective March 31. FES reconstructs the membership from the opening roster and announcement. It finds all 50 published ISINs on March 30, March 31, April 1 and June 30. Those four fund rosters were withheld from reconstruction. The index removal does not imply a delisting. [NSE Indices notice](https://www.niftyindices.com/Press_Release/ind_prs23022021.pdf) · [March 30 roster](https://taurusmutualfund.com/sites/default/files/2021-03/nifty-index-constituent-as-on-30_03_2021.pdf) · [March 31 roster](https://taurusmutualfund.com/sites/default/files/2021-04/nifty-index-constituent-as-on-31_03_2021.pdf) · [Four checkpoint results](../research/validation/nifty-membership/result.json)

Two clocks determine the result. When queried for the March 31 open with knowledge available before the announcement cutoff, the engine still selects GAIL. After that cutoff it can project the announced change. The current roster changes at the effective session open. The analysis uses midnight India time after the dated announcement as a conservative availability assumption. The opening roster PDF was created the morning after its as-of date, so the reconstruction first admits it on December 17. The documents were collected in 2026. Exact first-publication times and uninterrupted historical coverage remain unverified. Tata Consumer has no affirmative membership event before entry, which the engine records as unknown. [Contemporaneous report of the announcement](https://economictimes.indiatimes.com/markets/stocks/news/tata-consumer-to-replace-gail-india-in-nifty50/articleshow/81174678.cms) · [Source dates, URLs and hashes](../research/validation/nifty-membership/sources.json)

Open **Artifact library → Experiment index** and search for **March 2021 reconstitution**. Choose **Inspect saved result**. In **Historical membership**, select the March 31 formation at 03:44:59 UTC and then 03:45:00 UTC to follow either security across the change. The inspector shows the state, the two timestamps and the source from the saved ledger. From the checkout root, run the following commands to verify the source files and recompute the result. On another machine, add `--fetch` to retrieve the pinned public documents into the private archive. [Verification and causal boundary checks](../research/validation/nifty-membership/run.py)

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
$membership = (& $py research/validation/nifty-membership/run.py | ConvertFrom-Json)
Push-Location apps/engine
& $py -m qresearch.replay "../../outputs/verification/nifty-membership/$($membership.result_id)/complete.json"
Pop-Location
```

## Delivery status

The price panel, dated membership and payroll vintages meet the 30-day source-freeze milestone for this bounded sample. All three historical windows meet the 90-day comparison design. They come from one 2020 episode, so their result does not establish an advantage across market cycles. The six-month target still requires a reconciled private statement interval and two independently submitted derivations followed by reassessment. The twelve-month target also requires replication in an independent environment. The local fresh-process replays verify a narrower condition. [Time horizons and acceptance criteria](engine-roadmap.md)

| Area | Delivered evidence | Open boundary |
| --- | --- | --- |
| Data integrity | Bitemporal events, price/source hashes, decision and exit ledgers, frozen source assessment for history-backed research actions | Complete Nifty or S&P 500 history, external delisting valuations and independent price vintages remain absent |
| Four-component experiment | Matched static, macro, regime and combined trials, independent cash ledger check, versioned result and offline replay | The study uses a fixed historical protocol. Broker prices, costs and realized performance need independent observations |
| Profitability factor | Five annual tests using 360 filing-based issuer ranks and a next-close whole-share account. The primary rank correlation was −0.140, with net outperformance in two years. [Decision-level source and results](published-profitability.md) | The cohort was previously examined and uses retrospective adjusted prices. A broader point-in-time population would test a different claim |
| Paper reference | A ten-instrument fixture exercised the FYERS publisher, next-open fills, cash, NAV, restart and export. The actual ten-equity NSE historical candidate completed Strategy Survival and fresh-process replay. [NSE study](nse-momentum-reference.md) | The candidate failed the 3× cost gate. An authorized feed, current reference files and an eligible frozen candidate are required for the first forward observation |
| Broker-hosted execution | Existing Alpaca paper account snapshot and order inspection | Routing and durable broker reconciliation remain open. No broker order was submitted |
| Platform and learning | 45-area audit, 44-project catalogue, ATH comparison, dated releases, default-loss exercise and four historical HMM forecast origins with separately recorded assisted and independent attempts. [Forecast lesson](learning-workstation.md#hidden-markov-forecasts) | Advanced funding, provider streaming and the longer learning and research milestones remain on the roadmap |

[Unified directive](unified-implementation-prompt.md) · [Paper provider setup](paper-trading.md) · [ATH comparison](engine-references.md) · [Longer-term milestones](engine-roadmap.md)

## Implementation and operation

| Surface | Implemented entry point |
| --- | --- |
| Source and integrity | The Python registry actions `membership-audit`, `survivorship-lab` and `dated-allocation` use the existing quantitative job and export APIs. Normalized histories accept optional dated membership events. [Membership engine](../apps/engine/qresearch/membership.py) · [Integrity grading](../apps/engine/qresearch/integrity.py) |
| Experiment index | `GET /api/evidence/experiments` reads existing artifacts and event history. Two SQLite indexes support event lookup. `POST /api/evidence/actions/{action}` accepts an optional research plan and records a quantitative configuration hash. Search and inspect from **Artifact library**. [Index query](../apps/engine/evidence/experiment_index.py) · [Terminal interface](../apps/web/components/flagship/experiment-index.tsx) |
| Historical to prospective handoff | FYERS historical capture writes immutable research artifacts. The publisher writes atomic completed-bar envelopes for the existing gateway. Account and research services preserve their own source identities. Start the terminal with `.\start-flagship.ps1`. Start the publisher using the data-only instructions once current reference data and access are available. [Publisher and setup](paper-trading.md) · [Observed NSE research workflow](nse-momentum-reference.md) |
| Research evidence | The historical study uses BLS publication timestamps, independently reproduced ALFRED vintage values and signed whole-share cash flows. Its export includes all four curves, trades, membership decisions, inputs and source. The India project has its own held-out results, 18-layer Survival assessment and export. [Macro result](../research/validation/dated-allocation/result.json) · [NSE result](../research/validation/nse-momentum/result.json) |

The foremost operational dependency is a prospective strategy that passes its original research gates, together with a current entitled feed. A rejected historical candidate cannot be deployed under its original mandate. Days of prospective evidence, broker-side receipts and independently demonstrated learner mastery must accrue from actual events.

## Release verification

The full engine run passed 599 of 604 tests using CVXPY's SciPy preprocessing backend. Windows Application Control blocked five native executable tests. The thirteen measured data, research and paper-execution modules covered 686 of 722 branch exits (95.0%). Each reached at least 90%. A subsequent focused run passed all 58 paper-account and FYERS tests and covered all 36 transaction-cost branch exits, including a multi-day partial fill that retained its initial arrival midpoint. [Per-module counts, test scope and results](../research/validation/dated-allocation/verification.json)

All 41 gateway tests and 69 web tests passed, including the 16 required quantitative tests. TypeScript checking and the production build passed. At widths of 1440 and 390 pixels the browser opened a saved result, recovered from an incompatible dataset, exported the evidence and verified replay. The Nifty inspector displayed both sides of the membership change and its source. The median time across three warm reopenings of the dated Dow result was 290 ms on desktop and 268 ms at phone width in this run. [Browser timings and method](../research/validation/dated-allocation/verification.json)

In the research-project workflow, a second project identified all 180 previously accessed holdout sessions in identical synthetic data. Its own results stayed sealed. The original disclosure also survived a later capture in the first project. The actual NSE project had zero locally recorded matching sessions before its first reveal on December 6, 2026. External research exposure remains unknown. [Lifecycle verification](single-strategy-verification.md#december-2026-holdout-access) · [NSE audit](../research/validation/nse-momentum/holdout-audit.json)

The December 7 browser run recovered from an incompatible filing dataset and displayed the same January 2021 Microsoft filing, score and rank at both widths. It also verified that the four Nifty checkpoint rosters and the full membership ledger matched the first build. Default membership exports use a per-result directory so each build retains its complete source and dependency fingerprints. [Filing inspector checks](../outputs/verification/macro-regime-fn9pud/profitability-browser.json) · [Nifty evidence and build identities](../outputs/verification/macro-regime-fn9pud/nifty-membership/checks.json)

For the two optimizer checks on this Windows installation, CVXPY's supported SciPy canonicalization backend can prepare the same problems for the Clarabel solver. The following separate PowerShell session reproduced both checks using the installed packages. This option also applies when starting FES from that session.

```powershell
$env:CVXPY_DEFAULT_CANON_BACKEND = 'SCIPY'
Push-Location apps/engine
& '.venv/Scripts/python.exe' -m pytest tests/test_portfolio_design.py::test_design_and_view_direction tests/test_engineering_research.py::test_optimizer_against_independent_convex_formulations
Pop-Location
```
