# System architecture, data and research integrity

The flagship should remain a modular application on one workstation. React owns interaction, the Node gateway owns the browser boundary and bounded Node work, and Python owns the research registry, simulations, private ledger and reproducible outputs. This is already the deployed shape of the checkout. Extracting each model into a service would add schema coordination and deployment work to every numerical change. Consider a separate worker only when measured queue contention, hardware isolation or access control requires it. [Existing service architecture](implementation.md) · [Capability audit](engine-capabilities.md)

## Dependency and ownership

```mermaid
flowchart TD
  UI["Research terminal"] --> GW["Local gateway"]
  GW --> N["Daily backtest worker"]
  GW --> Q["Research registry"]
  GW --> L["Private portfolio ledger"]
  Q --> D["Frozen market and release inputs"]
  Q --> M["Numerical models"]
  M --> S["Account and scenario simulation"]
  Q --> E["Immutable experiment store"]
  S --> E
  L -->|Dated research snapshot| Q
  E --> V["Results and learning views"]
  V --> J["Dated learning attempts"]
```

| Layer | Public boundary and output | Inputs, computation and dependency | Validation and failure |
| --- | --- | --- | --- |
| 1. Financial data | Existing history import/normalize and macro-vintages actions return immutable dataset/result IDs | Raw bytes, instrument/series identity, time zone, observation, availability, capture and revision. Python adapters and local store. | Verify hash, rights, schema, identity, sessions and revision intervals. Reject duplicate, ambiguous or incomplete inputs with the actual provider reason. |
| 2. Mathematical core | Typed estimators, filters, solvers and seedable random samplers return parameters and diagnostics | NumPy/SciPy/scikit-learn/CVXPY on CPU. Local teaching implementations share units and test fixtures with reference engines. | Validate finite values, rank, PSD, normalization, solver status and convergence. Export ill-conditioned cases and explicit unavailable values. |
| 3. Financial engineering | Product + convention set + market state → dated price, sensitivities and residuals | Cashflows, curve nodes, vol quotes, model version, expiry and settlement. A pricing calculation lives in one authoritative engine. | Check analytic cases, units, bounds and grid refinement. Surface incompatible day counts, unsupported payoffs and failed calibration. |
| 4. Quantitative research | Frozen universe + features + hypothesis → fitted model, signal and dated forecast | Estimation confined to formation windows. CPU batches, reproducible seeds, stored fitted transforms. | Enforce unique forecast origins and label horizons. Keep rejected fits, failed specifications and same-date baselines. |
| 5. Macro and market intelligence | Archive + decision instant → as-of observations, eligible change or explicit fallback | Availability at chosen granularity, release/vintage and reference period. Current fixed-monthly path is conservative at midnight UTC. | Future release perturbation must preserve prior results. Reject overlapping intervals and inconsistent archive identity. |
| 6. Strategy and validation | Strategy snapshot + dataset + split/cost policy → decision series and trial record | Signals, rebalances, holding intervals, benchmark, costs and a unique research question. Existing validation/Survival code. | Purge overlapping label intervals, test sensitivity, evaluate an untouched period, report failed trials and effective sample size. |
| 7. Portfolio | Forecast/exposure + constraints → desired weights, then feasible share targets | Research scenarios and private positions have separate IDs. Python optimisers and existing share account. | Recheck weights and cash after rounding. Reject infeasible required positions, track drift and holdings eligibility. |
| 8. Execution simulation | Decision + eligible next bar → accepted/rejected orders, fills, cash and costs | Daily TypeScript next-open, Python share-account next-close and prospective paper fills carry explicit model IDs. | Monotone signal/fill time, signed shares/fees, available cash, collateral and per-currency conservation. No route from research to live orders. |
| 9. Risk and attribution | Valued, dated positions + scenario or benchmark → distributions and reconciled contributions | Loss currency, horizon, confidence, FX, initial marks and shock units. CPU vectorization only after reference checks. | Specify finite-sample VaR/ES, tail count and interval. Highlight missing prices and unexplained P&L instead of silently reallocating it. |
| 10. Knowledge and mastery | Concept version + experiment ID + submission → dated attempt | Browser journal isolates prompts, hints, predictions, derivations and independent implementation evidence. | Revisit later on a fresh case, retain retries and assistance, expose local-storage failure. Personal mastery needs a submitted answer. |
| 11. Orchestration and evidence | Catalog → schema → job → immutable result → export/replay | Bounded shared Python executor, Node worker, SQLite metadata, versioned files, dependency and source fingerprints. | Queue cancellation, duplicate submissions, failed jobs, restart, source/hash mismatch and separate tolerances for fitted floats. |
| 12. Frontend and reporting | Normal terminal routes consume typed action schemas, datasets, summaries and linked evidence | React panels select sources, dates, instruments, portfolio/benchmark and active experiment. Heavy calculation stays in its engine. | Test invalid selection → correction → run → inspect → export on desktop and phone. No health, price, learning or brokerage status inferred from an empty response. |

### Shared records

These are the target interfaces. Existing payloads keep their versioned readers while adapters expose the fields necessary for each use. Migrate persisted financial records with explicit fixtures. Introduce a new schema only at an actual integration boundary.

| Record | Minimum fields and identity | Existing owner or next adapter |
| --- | --- | --- |
| Instrument and asset class | Stable economic ID, issuer, asset kind, quote/base currency, venue, timezone, calendar, lifecycle and effective-date aliases | Normalized market panel with planned security-master and dated index membership records |
| Market and economic observation | Series or instrument, units/basis, reference period, observed time, available time or conservative date, capture time, revision interval, source hash, missing reason | History importer, macro archive and raw provider pages |
| Model and signal | Schema, code hash, parameters, training cutoff, fitted transform, origin time, horizon, forecast, eligible universe | Python study registry, per-fit HMM state and decision ledger |
| Strategy, order and fill | Versioned strategy, signal origin, account, requested and accepted quantity, side, order/fill time, price, fees, rejection, simulation model | Frozen strategy and appropriate execution engine |
| Transaction and position | Source-row identity, instrument/account/currency, event type, units, posted cash, fees, trade and settle dates, event links | Private ledger or paper account. Never merge them using a symbol or date alone. |
| Portfolio and scenario | Account boundary, as-of, NAV, quoted marks and FX, holdings and external flows. A scenario adds shock name, magnitude, units, correlations and base market | Ledger valuation → authorized frozen snapshot → read-only research payload |
| Experiment and result | Hypothesis, parent config and artifact IDs, sample, baseline, seed, environment, data hashes, fitted/failed status, diagnostics, decision and ledger trace | Existing content-addressed store, jobs and replay |
| Learning concept and evidence | Concept/version, prerequisites, derivation/reference, problem ID, attempt time, numeric/ledger or written submission, hints, feedback, reassessment | Existing learning notebook and browser-local macro attempts |

## End-to-end portfolio research

```mermaid
flowchart TD
  H["Preregister hypothesis and costs"] --> D["Freeze eligible inputs and vintages"]
  D --> M["As-of macro features"]
  D --> R["Filtered market states"]
  D --> F["Alpha and factor estimates"]
  M --> X["Static and conditional policies"]
  R --> X
  F --> X
  X --> B["Forward tests and simulated fills"]
  B --> A["Risk, performance and attribution"]
  A --> J["Report, learning attempt and replay"]
  J -->|New trial ID| H
```

A monthly inflation change, a rate in percentage points and an index-level difference mean different things. Freeze the series identity, transform, sign, lag, release cutoff, revision treatment, frequency, staleness and fallback before inspecting held-out returns. Start with the fixed exposure rule. Add the filtered regime or a factor signal through a separate trial with the same assets, dates, prices, rounding, financing and cost model. If the feature is absent, record the fallback and its reason. Preserve the constant rule on the identical sample.

Use forward, contiguous test windows. Drop training labels whose exposure intervals overlap each held-out fold and apply an embargo justified by the actual label horizon and serial dependence. Fit scalers, hyperparameters, pair selections and factor neutralization only inside the training boundary. Keep all attempted configurations including failures. Report raw trial counts, block length and sensitivity. Deflated Sharpe requires a defensible trial count and return moments. Probability of backtest overfitting requires enough comparable trials and split combinations. Leave either unestimated when its prerequisites fail. [Local validation protocol](../research/validation/protocol.json) · [Survival research](strategy-survival.md) · [skfolio purged validation](https://skfolio.org/generated/skfolio.model_selection.CombinatorialPurgedCV.html)

Track return and cost differences on the same realized dates. For downside forecasts, compare Brier loss and optionally reliability by bucket with counts. For allocation, display net wealth, drawdown, turnover, realized modeled charges, capacity assumptions and holding-period differences. Isolate static, macro-only, regime-only and joint policies. A membership exit, missing value, provider revision, delayed release, rejected fill or failed fit stays in the denominator or has an explicit exclusion reason. A duplicate observation, changed unit or a training cutoff after the forecast invalidates the comparison.

## Data sources, availability and rights

| Source and coverage | Information set and access | Integration decision |
| --- | --- | --- |
| FRED / ALFRED, US and international economic series | Keyed server-side series observations, reference dates and inclusive real-time intervals. Frequency, license, vintage depth and latest release differ by series. Day-level vintage records do not supply the release clock. | Use existing frozen archive and last completed Chicago day. Cap pages, respect rate responses and record key-free request identity. Intraday surprise trading would require authenticated actual release times and pre-release expectations. [API](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) · [Real-time periods](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html) |
| World Bank WDI, country indicators | Public API with annual or dataset-specific observations. The archive may contain modern revisions to earlier years. Reuse terms vary for third-party series. | Retain the retrieval timestamp and pages. Use for structural and cross-country context. Only a contemporary archive establishes historical availability for that version. [API](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation) · [Dataset terms](https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets) |
| OECD and IMF | SDMX datasets have dimensions, units, frequencies, revisions and changing structures. OECD documents request limits. IMF exposes SDMX 2.1 and 3.0. Historical vintages and intraday timing must be checked per series. | Select one flow and fixed structure, limit requests, cache responses and verify revision coverage before historical use. Fees, quotas and redistribution must be recorded for the chosen endpoint. [OECD usage guidance](https://www.oecd.org/en/data/insights/data-explainers/2024/11/Api-best-practices-and-recommendations.html) · [IMF API](https://data.imf.org/en/Resource-Pages/IMF-API) |
| ECB and BIS | SDMX rates, monetary and banking statistics. Incremental updates alone do not reconstruct what a decision maker saw at each original release. | Freeze dataflow/version, currency, unit, status, release metadata and raw responses. Verify the scope of history on the actual series. [ECB data API](https://data.ecb.europa.eu/help/api/data) · [BIS API](https://stats.bis.org/api-doc/v2/) · [BIS terms](https://data.bis.org/help/legal) |
| RBI DBIE and MoSPI eSankhyiki, India | RBI supplies downloadable historical statistics. MoSPI documents dataset-specific APIs, including WPI. Base years, chains, frequencies and revision dates matter for comparing Indian series. | Begin with a privately frozen file, dated release and unit metadata. Screen and scheduled dates alone cannot establish actual availability. Keep Indian and US market calendars distinct. [RBI handbook](https://rbi.org.in/Scripts/PublicationsView.aspx?id=24094) · [MoSPI platform](https://esankhyiki.mospi.gov.in/) · [WPI API manual](https://esankhyiki.mospi.gov.in/API/WPI%20API%20User%20Manual.pdf) |
| Price histories, actions and index constituents | Existing six-equity historical panel is retrospectively adjusted and fixed to survivors. Point-in-time total returns require contemporaneous membership, exits, splits, cash distributions and trading calendars. | Keep the existing panel for reproducibility and attach its limitation. Separate transaction-price history, total-return index, FX returns, dividends and delisting proceeds. [Normalized market panel](normalized-market-panel.md) · [Original study](../research/validation/README.md) |
| Consensuses, PMI, intraday depth, credit and derivatives surfaces | Contributor forecasts, message-level exchange feeds, default histories and complete tradable curves can require paid or restricted datasets. Cost, redistribution and historical availability were unverified for an entitled account. | Treat as optional. No feed subscription is required for this cycle. Require quote, permitted use, instrument mapping and measured coverage before assigning a study. |

### Economically interpretable tests

| Hypothesis to preregister | Predictor and benchmark | Evaluation and failure mode |
| --- | --- | --- |
| Inflation acceleration contains incremental information | Year-over-year growth in a CPI index or an explicitly defined month-on-month transform. Compare against the previous observation and expanding mean as baselines | Score one declared target vintage. Seasonal adjustment changes and base-year revisions can alter the information set. |
| Growth surprises move cyclical risk | Release minus archived consensus, scaled by training-only surprise volatility. Fall back to an AR forecast if consensus history is unavailable under a separately named trial | Compare the same event windows. A realized consensus downloaded later cannot identify the prior expectation. |
| Policy or curve slopes condition allocations | Difference of quotes in percentage points, same currency, source, tenor conventions and as-of instant. Compare against constant risky exposure and static duration | Report exposure, carry, total return and costs separately. A daily yield level cannot substitute for a bond return. |
| A mixed-frequency GDP nowcast adds information | A ragged panel with frozen vintage-wise transformations, expanding AR baseline and dated first-release GDP target | Score RMSE/MAE at consistent horizons, count missing releases, attribute forecast changes to revisions and new data. [NY Fed model](https://www.newyorkfed.org/research/policy/nowcast) |

## Groww and private portfolio boundary

Start with the existing offline import of stock orders, contract-note fills, fund unit allotments, broker cash statements, CAS/AMC records and dated holdings. Preserve the original file/hash, mapping, account, currency and row. A contribution from a bank account outside the portfolio is an external flow. A purchase funded inside the account exchanges cash for units. Keep trade date, settlement, ex-date and payment date distinct. Import duplicates idempotently and reconcile unexplained differences to independent cash and holdings statements. [Local ledger and import guide](personal-portfolio.md) · [Groww transaction reports](https://groww.in/help/my-account/ma-others/where-can-i-get-the-transaction-history) · [Contract notes](https://groww.in/help/my-account/ma-others/where-can-i-get-the-contract-note)

Groww's documented holdings and positions endpoints describe the current portfolio, and its order-list reference covers the current day. A historical reconstruction still needs the dated reports and closed positions. The advertised trading API plan at review time was ₹499/month plus taxes. The offline import costs no API subscription. No personal reports, credentials or accounts were used for this research cycle. [Portfolio endpoints](https://groww.in/trade-api/docs/curl/portfolio) · [Order history coverage](https://groww.in/trade-api/docs/curl/orders) · [Published plan](https://groww.in/trade-api)

Calculate NAV only for intervals with the required positions, marks, currency conversion and cash coverage. Chain subperiod returns around external flows for exact TWR when flow-date valuations are available. Label any daily approximation. XIRR requires dated signed external flows plus terminal valuation. Multiple roots or no valid root require an explicit status. Align the TRI benchmark's currency, calendar, distributions and cash treatment. Reconcile position P&L, FX, income, fees and unexplained effects to the total. Snapshot dated holdings to run factor, VaR/ES, stress and counterfactual weights. Each hypothetical run has its own account and assumptions. Exports intended for sharing omit private source rows. [Counterfactual design](personal-counterfactual.md) · [Personal accounting](personal-portfolio.md)

## Frontend and learning

Retain the shell's existing routes. In Research, select a frozen input once, run a study, inspect the selected date across signals, holdings and fills, compare a benchmark and export the result. Markets can group release calendars, macro inputs and regimes around an as-of control. Manage can group actual holdings, reconciliation, risk and hypothetical rebalances. The learning lab can open the corresponding model and reference without losing experiment context. Store portable route state using identifiers and dates, with owner checks before loading a private snapshot. Use a compact result summary for navigation and load large tables and released source archives explicitly. [Current shell and workflows](workstation-overhaul.md) · [Learning lab](learning-workstation.md)

Retain a fixed color per curve, including a prominent total portfolio. Use sign color for signed P&L and return cells and a neutral presentation for zero, missing or unavailable values. Provide dated tables for charts, labeled inputs and keyboard selection. On mobile move sequence and explanations above the wide data table. Delayed provider responses, missing prerequisites and invalid samples must retain the form so the user can correct and rerun. The shipped macro inspector and its browser check are described in the [validation report](macro-regime-validation.md).

## Feasibility and operations

| Choice | Start with | Trigger and evidence for any change |
| --- | --- | --- |
| Storage and schema | SQLite artifact/ledger metadata, immutable raw bytes and result JSON. Prefer Parquet/Arrow for validated columnar panels as volume grows. Cache by provider, vintage, query and digest. | Benchmark a representative multi-file analytical scan with DuckDB/Polars against pandas. Require identical records and units. Adopt PostgreSQL or a time-series database only for measured concurrent-write or time-window query requirements. [DuckDB](https://duckdb.org/docs/) · [Arrow/Parquet](https://arrow.apache.org/docs/python/parquet.html) |
| Research and computation | Local Python environment, locked dependencies, reproducible CPU reference, bounded queue, named seeds. Current study uses six assets and 1,255 scores. | A planning estimate for a local workstation is 4–8 CPU cores, 8–16 GB RAM, available local disk measured per panel. These are planning estimates. Compare Numba/JAX/Ray only after profiling time and memory, total compilation/transfer and numerical agreement. No dedicated GPU or cloud allocation for the shipped study. |
| Scheduling and lineage | Existing job registry, source digests, failure states, export/replay. Version code/protocol in Git and keep sensitive market/account data private. | Consider DVC for lawful large assets, MLflow for cross-run search, Prefect for real scheduled dependency chains. An external scheduler needs idempotent retries, job ownership, cancellation and repair after a partial run. [MLflow](https://mlflow.org/docs/latest/ml/tracking/) · [DVC](https://dvc.org/doc) · [Prefect](https://docs.prefect.io/) |
| Operations and deployment | Existing Sites build and local gateway, token-protected engine, source-scoped provider keys, schema validation, capped payloads/jobs and distinguished errors. Log job, source and failure class without secrets or personal lines. | CI should run deterministic offline checks per change, authorized provider smokes separately and numerical reference suites on a pinned image. Use containers only to solve a reproduced dependency/platform discrepancy. Publish aggregate fixtures only after permission/rights checks. |
| Cost and accessibility | Public developer tools, local storage and synthetic cases require no additional service subscription. Macro providers and educational materials each have their own usage terms. | Optional entitled historical prices, complete membership, depth/surprise archives, institutional risk feeds or a cloud worker need separate budget/rights estimates. No institutional data or cloud spending was assumed. |
