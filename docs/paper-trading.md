# Flagship systematic paper trading

Flagship now has a prospective paper-account service, distinct from historical backtests, the old browser account simulator, and user-recorded Survival evidence. All fills are labeled `q_simulated`; broker verification and live order submission remain false.

## Use in the terminal

1. Choose **Deploy saved result to paper** from Backtests, **Deploy saved portfolio to paper** from Portfolio engineering or Allocation replay, or deploy a saved custom project version.
2. Review the frozen draft: market, provider adapter, capital, schedule, costs, participation and risk limits. Defaults are configurable modeling assumptions, not exchange fee schedules. Choose daily bars first, or one-minute bars for intraday execution.
3. A standalone strategy gets independent capital. Combined allocation blends targets in one shared account. Funded sleeves receive separate cash budgets; selecting this mode for a saved research portfolio expands its saved sleeves. The setup can also add strategies from existing frozen paper drafts. Budgets must sum to one. Existing test accounts are never transferred into the new portfolio.
4. Save, check readiness, then activate. An unconfigured provider cannot activate. USD and INR accounts have separate totals, with no implicit FX conversions.
5. The gateway starts the Python runner when Flagship starts; it does not depend on an open browser. The computer and gateway must remain running. Start/stop runner controls affect scheduling; pause cancels pending orders for an account. Resume retains holdings and cash. Stop archives marked holdings without inventing liquidation trades. Simulated liquidation queues bounded market sells and continues on eligible decisions until holdings are sold, subject to liquidity and data availability.

The dashboard shows actual holdings separately from intended targets, cash reservations, unsettled proceeds, dividend receivables, orders, modeled fills, NAV, drawdown and processing exceptions. Copy the deployment ID into Survival's automated-record field to evaluate the exact saved research mandate. A funded or altered mandate cannot masquerade as that original research portfolio. Existing manual paper records are untouched.

### Research version checks

The [reversal test](../apps/engine/tests/test_paper_research_sleeves.py) computes a separate scalar reference from two artificial close series. Yesterday's 20-return z-score selects assets. Equal or inverse-volatility sizing uses data through the decision close. A 1% annual volatility target uses 21 prior daily portfolio returns. With regimes disabled, both research and paper must match the reference within 1e-12 across five closes. The service reopens the same store before the opening fills. The test checks commissions, slippage, whole shares, sale proceeds and settlement. Full liquidation consumes the exact cost basis while partial sales retain proportional cost. This exercises a service restart within one process on a synthetic calendar.

When a saved experiment has [four component versions](single-strategy-lifecycle.md#comparing-four-component-versions), paper registration verifies the source fingerprint against the installed engine. It rebuilds the parent settings from the saved request and verifies each setting and digest. It then resolves the selected strategy, giving a separately funded signal 100% of its own account. Readiness and processing repeat the checks. A mismatch blocks the next decision before consuming a new bar. Preserve the existing ledger and review the engine and mandate before creating a new version.

In the ledger export, `config.snapshots[reference].source.components` is the historical parent. `config.research_versions` maps each research strategy's zero-based index in `config.spec.strategies` to its resolved signal, sizing, risk and execution fingerprints. Funded selections can differ from their parent. These fingerprints describe the historical adapter settings. The paper account's actual costs, liquidity limits, risk controls and whole-share execution are specified separately in `config.spec`. Strategy Survival checks those mandate fields independently and rejects component mismatches for automated attribution. Legacy records without component metadata retain their earlier checks and receive no retroactive version evidence.

The source fingerprint covers the complete archived research source set. Even edits to another included module change it. A matching hash proves the recorded source bytes agree. It cannot establish numerical agreement, vendor authenticity or profitability.

## Research sleeves and decision timing

In **Deployments → Decision and holdings**, select **Compare positions** to read the verified ledger. The displayed decision predates the comparison bar’s open. The table compares its targets with actual weights at the closing mark. A positive gap means overweight in percentage points. Select **Refresh comparison** to read later events. The separate holdings table can show a newly calculated target for a future session. [Desktop and mobile evidence](goal-checkpoint-2026-12-12.md)

Strategy Survival checks a single unsplit research mandate against its archived source and dataset fingerprints, capital, costs, schedule and risk limits. Changed accounts, including portfolios with tighter risk limits, remain available for separate monitoring. A legacy ledger without a matching fingerprint cannot establish that exact attribution.

Open a completed run in **Portfolio engineering** and select **Prepare prospective paper setup**. In **Deployments**, choose **Funded sleeves** to give each signal its own cash and holdings. For example, a saved 65% and 35% research mix becomes capital fractions of 0.65 and 0.35. Each account applies its own signal to 100% of that account’s budget, subject to the frozen allocation and risk rules. Returning an intact split to combined or standalone mode restores the original research mix. Combining signals before risk scaling can produce different weights from funding them separately.

The server reads each saved experiment once per registration and retains the full request, data fingerprint, provenance, blocked gates and candidate decision. Direct research drafts can be inspected after a failed gate. Activation requires eligibility and a saved paper candidate decision. If the review changes, prepare a new draft. The project workflow keeps its separate strategy version, validation and source checks.

The ledger export includes a monitoring summary. A comparison requires an active target-based decision recorded strictly before the marked bar opened. The most recent comparison shows the decision time, bar open, close, prior targets and actual closing weights. Each funded sleeve contributes in proportion to its marked NAV. The mean sums absolute instrument weight differences per matched bar, then averages across matched bars. Unmatched marks still count toward NAV history. An explicit all-cash target counts as a target.

On December 12, 2026, a 1440 and 390 pixel browser check used a copy of the ten-stock NSE development data through January 1, 2025. It saved and reloaded a ₹65,000 momentum and ₹35,000 moving-average draft. The combined study’s walk-forward drawdown reached 18.0% against a 15% limit. Readiness flagged the breach. This was a historical workflow check, with no activation or provider-backed observations. A separate [artificial reversal test](../apps/engine/tests/test_paper_research_sleeves.py) exercised both account modes through next-open modeled fills, fees, cash and ledger replay. [Browser verification](../apps/web/scripts/verify-paper-costs.mjs) accepts the completed run directory from [the isolated fixture builder](../apps/engine/scripts/paper_sleeve_fixture.py) in `Q_SLEEVE_CHECK_DIR`.

## Provider connection contract

### FYERS NSE daily publisher

For separate stock and ETF closing schedules, keep separate reference files and output directories. Each directory holds one feed identity. The [historical timing check](nse-session-audit.md#when-the-closing-auction-started) distinguishes normal trading from the August and December auction rules. The publisher rejects a capture starting before the previous publication, a generation timestamp earlier than the start or a bar receipt, and a request spanning a closing boundary. Fixture tests preserve the last published bytes in each case, then retry with complete inputs and retain first receipts.

#### Routing separate daily schedules

The existing single-file configuration still works when no split feed or route map exists. For two schedules, place a private `.data/paper-feeds/fyers-IN-1d.routes.json` at the gateway root. The example illustrates symbol membership only. Use the complete, independently verified roster from each publisher reference.

```json
{
  "stocks": ["AXISBANK.NS", "M&M.NS"],
  "etf": ["NIFTYBEES.NS"]
}
```

Run the two publisher processes with their respective references and `--directory ../../.data/paper-feeds/stocks` or `--directory ../../.data/paper-feeds/etf` from apps/engine. Each writes its own `fyers-IN-1d.json`. The map and both directories belong on the backend. No credentials belong in the map. Keep each group disjoint, with one to thirty symbols. The assignment to a closing schedule needs external review. Routing does not infer eligibility from a ticker.

Use **Deployments → Check readiness** on each daily INR account with provider `fyers`. The gateway receives the frozen universe through the authenticated engine request. An account may use a subset of one group. Mixed, unlisted or duplicate symbols block selection. Each completed session must contain the whole mapped group. The presence of scoped feeds without a map blocks fallback to the root feed. Preserve source, calendar, rules and prior receipts when moving an existing publisher. A changed identity requires a new deployment. The engine also refuses a publication older than the last accepted one. Existing engine-version checks still apply to deployments frozen before a code change.

Check the displayed UTC publication time, next session and scheduled close in IST before activation. An unavailable feed should be restored through its publisher and checked again. The [offline browser exercise](../apps/web/scripts/verify-daily-routes.mjs), run by `node scripts/verify-paper-costs.mjs --bonus` in apps/web, uses invented bars, calendars and identities. It activates both test accounts, rejects a mixed draft, restarts the engine, tests rollback, stale and missing stock data, and recovers without using the ETF feed for stocks. It performs no authenticated market capture.

The backend publisher captures explicitly mapped NSE cash equities using the FYERS V3 History API. A separate historical capture produces a content-addressed research dataset for **Portfolio engineering** or **Research projects**. Prospective mode polls for newly completed exchange sessions and supplies the existing internal simulator. Each bar retains its actual first receipt time. The publisher refuses incomplete batches, changed previously checked bars, changed session definitions and expired action coverage. A failed refresh leaves the previous complete envelope in place. Its heartbeat expires after five minutes. The current publisher polls daily candles. WebSocket quotes, depth, options, OAuth refresh and broker order routing remain open.

1. In FYERS, create an app with the Market Data permission, register its redirect URL and complete the account owner's authorization flow. Place `FYERS_APP_ID` and the authorized `FYERS_ACCESS_TOKEN` in the publisher process's environment using your local secret configuration. Renew expired authorization through FYERS. Never paste tokens into a research specification. FYERS documents daily batches of up to 366 days, five years of Standard daily history and plan-specific quotas. Each local historical batch uses at most 200 declared sessions. The watch loop polls every three minutes and checks an existing completed bar between sessions. A 429 response aborts the batch. The publisher does not verify the account's plan or remaining daily allowance. [Authentication](https://fyers.in/api-docs/v3/getting-started/authentication/) · [Plans](https://fyers.in/api-docs/v3/getting-started/plans-and-limits/) · [Daily bars](https://fyers.in/api-docs/v3/api/market-data/historical-data/)
2. Prepare private historical reference JSON with `instruments` mapping terminal symbols such as `RELIANCE.NS` to their verified ISINs, a chronologically ordered `sessions` array of exchange dates, and strings for `calendar_source`, `instrument_source`, `selection_note` and `adjustment_note`. Include a cash-equity or ETF benchmark, name the universe selection date, and describe action adjustment uncertainty. Calendar mismatches invalidate the capture. Research periods are anchored to the last session in the archive. The project dataset records actual coverage.
3. Prepare the prospective reference separately. Supply the same `instruments` mapping, `calendar_version`, `rules_version`, `calendar_source`, `settlement_source`, `actions_source`, `raw_price_source`, `price_basis` of `raw`, `actions_complete_through`, a `sessions` array and an `actions` array. Each session needs `date`, `open`, `close` and `settlement` in the feed schema below. Supply the actual exchange calendar, settlement schedule, source-backed raw unit convention and corporate actions through the current time. Use an empty actions array only for a verified event-free interval. A calendar guess or an unknown adjustment basis is insufficient. Include the strategy's warmup and at least the next eligible session. Extend source attestations as time progresses. Start with a separate publisher shell.

```powershell
Push-Location apps/engine
$py = (Resolve-Path '.venv/Scripts/python.exe').Path
& $py -m scripts.fyers_daily_feed --reference '../../.data/fyers/history-reference.json' --capture-history
# In a separate shell from the terminal, with the same engine working directory
& $py -m scripts.fyers_daily_feed --reference '../../.data/fyers/paper-reference.json' --watch
Pop-Location
```

4. Open **Research projects**, select **IN**, **FYERS frozen NSE archive** and enter the printed historical archive ID. Select a time-series momentum sleeve, inverse-volatility weighting, daily rebalance, ₹100,000 starting virtual capital, long-only and gross limit 1. Choose the actual covered benchmark and predeclared 10–20 names and record explicit cost assumptions. Capture the project dataset, run its development trial, complete Strategy Survival, review any failed gates and freeze only an approved candidate. The project research engine uses its recorded fractional account conventions. Next-open paper fills have separate share, fee and settlement accounting.
5. Create the automated paper draft with provider `fyers`. Verify readiness in Deployments. Activate only against current verified feed coverage. The runner accepts decisions after activation and can stay in cash. Keep the publisher and the flagship gateway running. Restarting uses the existing paper ledger and first receipt times. Use the deployment export to inspect signal, fill, rejection and reconciliation records. A successful historical import or contract test alone cannot establish a prospective result.

### Selected US integration: Massive data and Alpaca paper execution

The selected broker-paper architecture is Massive for strategy data and Alpaca's paper account for eventual order execution. Flagship's existing simulator remains a distinct execution source; activating a Flagship simulation does not send Alpaca orders.

**Implemented connection stage:** Connections and Deployments include an Alpaca paper connection and an on-demand account snapshot (USD balances, positions and latest 100 orders). Only `https://paper-api.alpaca.markets` is addressable. Authentication is verified against an active USD paper account; there is no configurable live URL and no order-submission endpoint. Account marks are reported by Alpaca, not relabeled as Massive prices. The snapshot is not a complete broker activity ledger, independent account allocation, or broker-verified real-money performance.

Enter paper keys in the local connection dialog or set `ALPACA_PAPER_API_KEY` and `ALPACA_PAPER_SECRET_KEY` in the gateway environment and select **Verify backend keys**. UI-entered keys remain only in gateway memory until disconnect/restart. They are not persisted in browser storage, logs, research context, or the Python engine's environment. Set `MASSIVE_API_KEY` in the backend environment or use the existing Massive connection dialog separately. Never put keys in source control or chat.

**Not implemented yet:** automated Alpaca order routing, durable broker order reconciliation, a prospective Massive feed publisher, and mapping independent deployments/funded sleeves to broker accounts. Broker deployment activation remains disabled. A connected paper account must not be presented as an operating systematic deployment. Alpaca paper fills will have their own execution model, distinct from Flagship's modeled fees, slippage and settlement. A single broker paper account also cannot be presented as multiple independent fresh-capital accounts.

References: [Alpaca paper trading](https://docs.alpaca.markets/us/docs/paper-trading), [orders](https://docs.alpaca.markets/us/docs/working-with-orders), [Massive aggregates](https://massive.com/docs/rest/stocks/aggregates/custom-bars).

For Flagship simulation accounts, there is **no automatic conversion of Yahoo, Massive historical caches, CSV imports or synthetic scenarios into a forward feed**. To activate, a separately configured provider publisher must atomically replace `.data/paper-feeds/<provider>-<US|IN>-<1d|1m>.json`. The gateway exposes this only to the authenticated Python engine; provider credentials must remain in the publisher/backend. The selected Massive/Alpaca integration above does not yet publish this feed. Indian market provider selection remains separate.

`GET /integrations/engine/api/paper/catalog` returns the strict deployment, feed and order schemas. Each feed envelope includes:

- Explicit provider, source, market, interval and `raw` price basis; a UTC generated timestamp no more than five minutes old.
- Versioned calendar and market-rule identifiers. Sessions have explicit UTC opens, closes and settlement timestamps. Holidays are absent sessions, never synthesized weekdays. Coverage must include history and at least the next eligible session. Keep identifiers stable when extending the same calendar/rules; substantive changes require a new deployment.
- Completed OHLCV bars with symbol, session, start, end and original receipt timestamp. Daily bars cover the entire declared session; minute bars cover exactly 60 seconds. Duplicate, incomplete, future-dated and out-of-session bars are rejected.
- Corporate actions require stable IDs, effective times and an explicit completeness horizon. Unknown dividend pay dates leave cash in receivables. At the same instant the ledger processes a prior bonus release, split, post-split dividend and new bonus in that order.
- Report a split and bonus separately. A 2-for-1 split plus four additional units per post-split share uses `split` amount 2 and `bonus` amount 4. Each prior share contributes ten units to valuation and two to available inventory. Historical signal prices adjust by ten. Total cost stays unchanged. Working orders are cancelled on the unit change. Overlapping actions while units remain locked require reconciliation.
- A `bonus_release` must match the grant by `bonus_id`, symbol and amount. Supply a unique opaque `receipt` reference and a timezone-aware `received_at` for evidence of both credit and sale eligibility after the grant. Include `account_ref` in the form `<32 lowercase hexadecimal deployment ID>:<zero-based sleeve index>` (index 0 for a shared account). Never use a broker account number. Set `credited_units` to the positive whole quantity newly confirmed by this receipt. The grant ratio stays in `amount`. Each partial credit needs a distinct event ID and receipt. Unscoped releases are rejected.
- The release takes effect no earlier than receipt and no later than feed generation. Newly published FYERS releases must take effect after both the previous publication and the latest session opening already reached. Preserve the original receipt time when recording late evidence. The runner applies each release at the next eligible opening boundary and checks previously consumed actions for every provider. A credit exceeding the outstanding entitlement blocks processing. Without a release, even liquidation waits for locked units. The publisher must verify the underlying evidence. Schema validation cannot authenticate a reference. Never infer receipt from a listing or ex-date.

The publisher is responsible for verifying vendor entitlement, exchange-session coverage, raw price units, event completeness and the source of settlement dates. A file declaration is not independent vendor verification. Flagship checks schema, identity, timestamps and continuity but does not certify the external publisher. Missing feeds, stale heartbeats, revised previously consumed bars, calendar/rule changes and incomplete actions block processing visibly. The user must choose/configure actual providers before any market account can run.

## Feed identity at activation and restart

Activation and resume each read one feed envelope. The account records the source identifier, fingerprints the strategy universe’s warmup bars, and links the exact envelope it checked to the control event in the exported ledger. **Deployments → Market data source** displays the pinned identifier for accounts activated with this feature. A provider label can cover multiple source mappings, so switching the identifier under the same provider and rules blocks subsequent processing, resume and simulated liquidation.

The FYERS publisher supplies cumulative history. If a later envelope drops a consumed warmup bar, the account reports the omission before processing a new bar. Restoring the original record allows processing to continue. The account also fingerprints its instruments’ effective corporate actions through activation and each processed bar. A newly effective dividend is eligible on its ex-session. Inserting, removing or changing an event behind the recorded cutoff requires review before further processing. These checks compare supplied records across time. Entitlement and the completeness of a provider’s first submission still require independent evidence. [Implementation](../apps/engine/paper/service.py) · [Restart regressions](../apps/engine/tests/test_paper_trading.py)

## Decision and accounting conventions

- Decisions use only completed bars received by the recorded decision time. Daily decisions have a 60-minute arrival window after the close; minute decisions have a two-minute window. Older missed decisions are recorded as missed, never manufactured as timely signals. Activation starts with fresh cash; historical bars warm up rules but do not create past positions.
- Saved terminal and research adapters retain their daily-bar semantics. One-minute strategies use the explicit custom adapter; switching a saved daily strategy to minute lookbacks is rejected rather than silently changing its meaning.
- A modeled fill requires an eligible bar starting strictly after the recorded decision and no earlier than the end of the signal data. Daily market orders use the next eligible open. A receipt delay can make an opening ineligible; the service does not backdate decisions to obtain it.
- On restart, existing pending instructions may reconcile against subsequently received completed bars. Fresh decisions for elapsed windows are skipped. Partial/missing session groups stop progression rather than silently filling gaps.
- Market and stop fills include configured slippage; limit fills never violate the limit. Stop gaps use the worse of the opening and trigger prices. A stop-limit cannot fill within its activation bar. OHLC bars do not reveal queue position or intrabar ordering; those are not claimed.
- Liquidity capacity uses only volume received before the execution bar, multiplied by the configured participation fraction. All orders and funded sleeves share a per-instrument capacity budget; sleeve registration order gives deterministic priority when demand exceeds capacity. DAY orders expire at their eligible session close; GTC explicit orders persist until filled, cancelled, paused or superseded by a target rebalance. This is a participation cap, not a market-impact model.
- Buys reserve settled cash. Sells reserve held shares and credit unsettled proceeds until the supplied settlement time. Opening gaps recheck cash and exposure; buys clip to affordable whole shares. Sale proceeds do not fund same-session buys. Target sizing also respects existing gross exposure, so reallocation can take multiple sessions while sales settle.
- Splits adjust holdings and basis; fractional residuals become modeled cash in lieu at the next supported opening. Working instructions for the affected symbol are cancelled rather than retained in obsolete units. Dividends accrue to prior holders, with payment into settled cash only when a supplied pay time is reached.
- NAV reconciles to settled cash + unsettled proceeds + dividend receivables + marked shares. Prices use synchronized opening marks across instruments for fills and closing marks for final NAV. Drawdown halts and strategy failures pause the account and preserve previously valid accounting.

## Custom Python and JavaScript strategies

Saved source is resolved from Flagship's immutable development snapshot, not editor text. Add `paper_adapter.py` exporting `decide(context)` or `paper_adapter.mjs` exporting `decide(context)` to the strategy before saving its version. Select language and target/order output in deployment setup.

The context contains `schema_version`, decision/data timestamps, causal raw history, known corporate actions, the paper account, frozen parameters and persisted strategy state. Return exactly one of `targets` (symbol-to-weight map) or `orders` (an array satisfying the order schema), plus optional JSON `state`. Explicit orders support market, limit, stop and stop-limit with DAY/GTC. Limits/stops require minute data. Combined portfolios require targets; explicit-order strategies belong in standalone or funded accounts. Flagship, not the strategy, owns fills and cash.

Custom activation requires Docker with a Linux-container runtime and an already installed pinned image ID configured in `Q_PAPER_PYTHON_IMAGE` or `Q_PAPER_JAVASCRIPT_IMAGE` (`sha256:<64 hex characters>`). No image is pulled or installed automatically. The image ID is frozen with the deployment; configure it before registering the runnable version.

Workers receive no host mounts, forwarded credentials or network access. They run as an unprivileged user with a read-only root filesystem, dropped capabilities, no-new-privileges, a bounded temporary filesystem, CPU/memory/process limits, a 20-second deadline and bounded output. The source bundle is restricted to 2 MB and safe relative paths. The runtime/image checks fail closed. Host verification of actual Docker execution is still required wherever this optional runner is configured; an unavailable Docker runtime leaves custom deployments blocked, while trusted built-in adapters remain usable.

## Order-level transaction costs

In **Deployments**, select an account, choose **Inspect order costs**, then select an order. The report reads the verified event ledger and the original feed captured with each processed bar. It shows the decision mark, fills, fees, remaining shares and the last known mark at termination in the account currency. A positive shortfall is a cost and a negative shortfall is a saving. Refreshing the report reads the latest ledger head. **Export verified ledger** includes the same order-level calculation and its source identifiers.

For a buy use sign +1 and for a sell use −1. The filled price difference is the signed sum of filled shares times (fill price minus decision price). The decision price is the account mark when the order was created, including for limits and stops. At cancellation or expiry, the opportunity cost is the signed remaining shares times (last known terminal mark minus decision price). Total shortfall is the filled price difference plus modeled fees plus opportunity cost. An open remainder has no final opportunity cost. If a split cancels outstanding shares, the terminal prices use a different share basis and the report withholds that amount. A fully filled order has zero opportunity cost.

An optional `opening_quotes` array in the feed supports attribution of the filled price difference. Each entry supplies `symbol`, `at`, `received_at`, `source`, `bid` and `ask`. Its timestamp must equal an observed bar start. Both prices must be positive and the ask must be at least the bid. Quotes are post-trade evidence and their original receipt time remains visible. The first eligible bar defines simulated arrival. With its bid/ask midpoint, the report separates the signed movement from decision to arrival and from arrival to fill. These two components sum to the filled price difference. A bar-only feed leaves them unavailable while retaining the filled price difference. The modeled fill price already includes modeled slippage.

In the deterministic test, 10 shares of a 45-share buy filled at $10.01 against an $11.00 decision mark. The $10.30 opening midpoint gave a −$7.00 decision-to-arrival movement and a −$2.90 arrival-to-fill movement. Fees were $0.1001. The 35 unfilled shares expired at the $11.00 mark, giving total shortfall of −$9.7999. A sale with no opening quote had $10.1999 total shortfall. These amounts describe an isolated fixture. [Independent expected amounts and account tests](../apps/engine/tests/test_paper_trading.py) · [Ledger calculation](../apps/engine/paper/shortfall.py)

The December 7 full-terminal check followed the order through the local gateway, account API and ledger export at widths of 1440 and 390 pixels. On this 10-event account with three orders and two fills, a warm local export, integrity check and attribution took a median 4.16 ms across five runs. The default paper store contained zero orders and fills when checked. [Browser results](../outputs/verification/paper-costs-B7j1Lq/checks.json) · [Timing measurements](../outputs/verification/paper-costs-B7j1Lq/timing.json) · [CFA Institute methodology, including the delay cost decomposition](https://cdn.finexetf.com/docs/CFA_Institute_Investment_Series_CFA_Institute_Portfolio_Management.pdf#page=1117)

## Persistence, evidence and APIs

The private `.data/paper` store contains a SQLite checkpoint and an append-only hash-linked event ledger, plus immutable input/source snapshots. Registration freezes configuration, actual installed dependency versions and engine source. Changed engine code blocks execution and requires a reviewed new deployment; it never silently updates an existing account. No original research artifact is rewritten.

Events contain compact state changes rather than repeated whole-history snapshots. Checkpoints and event writes commit in the same transaction. Bar keys prevent duplicate fills on retry/restart. Export verifies the hash chain, frozen configuration, source/input snapshots and reconstructed checkpoint. This is deterministic ledger replay, not proof that a price provider's declarations are true.

The authenticated `/integrations/engine/api/paper` API exposes:

- `GET /catalog`, `GET/POST /deployments`, `GET /deployments/{id}`.
- `GET /deployments/{id}/readiness`, `POST /deployments/{id}/control` with activate/pause/resume/stop/liquidate.
- `GET /deployments/{id}/orders`, `POST /deployments/{id}/cancel-order`, and paged `GET /deployments/{id}/events`.
- `GET /deployments/{id}/transaction-costs` verifies the source ledger and returns each order in its sleeve and currency with the ledger head.
- `GET /deployments/{id}/export` and `/evidence`; automated evidence is labeled `q_automated_simulation` and stays separate from manually recorded paper events.
- `POST /runner/start` and `/runner/stop`. A fresh Flagship process starts its runner; per-account lifecycle state persists.

Survival accepts an optional `automated_record_id`, mutually exclusive with `forward_record_id`. Modeled costs are not represented as independently observed cost drift. Annualized performance inference remains suppressed in automated evidence until cadence and sample assumptions are independently reviewed. Minimum-observation rules still apply.

## Validation and operational limits

Paper tests cover independent cash/NAV invariants, fees, gap sizing, settlement, splits/dividends, partial fills, stop/limit behavior, missing sessions, revision detection, pause/resume, immutable exports, custom-source validation, API authorization and restart deduplication. Gateway tests check explicit feed selection and prohibit historical fallback. Run the required web quant tests, TypeScript checks, production build, gateway suite and Python suites before release.

This implementation does not include a configured vendor publisher, an installed custom-worker image, broker paper order routing, live orders, FX conversion, shorting, leverage, options, auction modeling or tick-level execution. The Alpaca connection stage above adds paper account inspection only. Provider-backed end-to-end acceptance and container isolation acceptance require the chosen external services/runtime; deterministic fixtures are not live-market verification.

### Dated release verification

The NSE reference audit compares a proposed FYERS daily reference against 66 elapsed exchange sessions, including the November Muhurat opening, the December 7 closing-auction change and a dated dividend. Its raw OHLCV check accepts a frozen FYERS history archive and compares each provider observation with the final NSE report. [Reference audit and reproduction](nse-session-audit.md)

For publisher enforcement, pin the audit’s `raw_price_baseline_sha256` in the paper reference and supply `--nse-source-directory` on startup. Every publication checks the supplied historical baseline before replacing the feed. On restart the publisher also requires every previously announced exchange session, including a future session with pending paper orders. [Publisher verification and scope](nse-session-audit.md#enforce-the-baseline-during-publication)

The ten-symbol FYERS fixture covers historical capture, the file publisher, momentum decisions, inverse-volatility sizing, next-open fills, settled cash, NAV, a restarted runner and export. A split now cancels a pending first purchase even when the account has never owned the security. Unrelated orders retain their reservations. The observed NSE research candidate failed its three-times-cost requirement and remains rejected. [NSE historical study and replay](nse-momentum-reference.md) · [Release verification](dated-allocation.md)

For an ongoing deployment, extend the same reference calendar and keep all previously published sessions. The publisher supports up to 2,700 declared sessions and keeps the gateway’s 32 MB envelope limit. Each provider request covers at most 200 sessions and 366 calendar dates. Consecutive requests overlap by one session. A changed closing candle or an extra market day between batches invalidates publication. On restart the publisher compares the preceding known candle before appending fresh observations. A two-symbol fixture covering 408 sessions verified this across a year boundary, including preserved first receipts, missing-session detection and rejection of inconsistent overlaps.

### Earlier verification record

- Complete Python suite: **248 passed**, including 22 focused paper tests. Existing Starlette deprecation and nonfinite skew-fixture warnings remain.
- Gateway suite: **27 passed**. Web quant and related research/portfolio/color contracts: **43 passed**.
- TypeScript checking, production application build and tracked-diff whitespace check: passed; Sites integration retained.
- Browser visual inspection could not run because the computer-use sandbox failed to start. No visual QA claim is made.
- No provider publisher or Docker executable was available/configured for actual market-feed or container execution acceptance. Readiness gates and deterministic fixtures were tested; external integration remains to be verified after configuration.
