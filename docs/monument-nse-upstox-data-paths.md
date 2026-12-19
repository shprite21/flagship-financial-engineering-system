# Monument data split: permitted NSE UDiFF daily history and private Upstox

Baseline for this increment: `cdf0d0ba680c7b7a9f0665f95db84289cf14939c`.
The existing `research/labs/index-derivatives/src/backtester.py` remains a
directional asset-return research reference. Its lagged-position times asset
return is **not** a contract premium P&L model. Do not change its archived
results. The distinct daily derivatives path uses contract premium marks and
integer cash accounting.

## What the sources permit and prove

| Path | Use allowed by this implementation | What it cannot establish |
| --- | --- | --- |
| NSE UDiFF local files | Ingest a dated F&O archive legally supplied for private local storage and the declared purpose. Expected terms and dated contract identity must match. A distinct authorization is needed for replay/backtesting, not merely to inspect data shape. | The fact that an official archive is downloadable does not grant permission to scrape, retain or simulate. EOD fields do not disclose opening trade time, bid/ask, a fill, multi-leg simultaneity or queue position. |
| Upstox option contract and REST chain | Optional owner-local one-expiry, read-only snapshot (premium, quotes and sizes, IV/Greeks when present), using the owner's privately supplied data-read token. The tool path remains separately scoped from any order API. | Local receipt of a REST response does not give exchange per-side book time, completeness, source sequence or a quote's age. A missing field stays missing. Provider Greeks are observations, not calibrated forecasts. |
| Upstox V3 decoded receipts | Local clock/gap diagnostic of a previously recorded permitted stream; distinguish provider tick and last trade from local receipt. | The published envelope clock and locally assigned sequence cannot prove actual exchange quote age or packet completeness. It is not an executable capture/fill adapter or a retrospective tape. |
| Existing NSE archive coverage | Compare retained audited daily aggregate evidence. | A session count/raw date range, prior provider download or public sample claim does not create market-data rights or verify new historical P&L. |

Sources checked 19 December 2026: [NSE F&O daily reports](https://www.nseindia.com/all-reports-derivatives),
[NSE website terms](https://www.nseindia.com/static/nse-terms-of-use), and
[NSE research data access](https://www.nseindia.com/static/research/research-initiatives).
NSE website terms restrict automated collection and separately prohibit
virtual trading/simulation with website data; no scraper is added. Use a
source agreement or verified vendor permission that covers the actual delivery
and uses rather than a generic acknowledgment of the public website terms.
No website raw options ZIP was downloaded or put in this repository.

Upstox's [API usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/)
permits owner-private local storage and use for research/backtesting and
paper trading, but not sharing received market data with third parties.
Its [current rate-plan documentation](https://upstox.com/developer/api-documentation/rate-limiting/)
distinguishes the standard plan and Upstox Plus expired-instruments access;
a working funded account, per-user access, future pricing or coverage is
not promised. Official fields:
[REST option chain](https://upstox.com/developer/api-documentation/get-pc-option-chain/)
and [V3 WebSocket feed](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/).

No other source, including a third-party aggregate advertised as free,
is admitted by default. No Kaggle licensing/coverage assurance or
Yahoo-volume/participant claim follows from including those names in the
proposed design. No credentials, raw/normalized broker data, capture archives,
or private storage were transferred or committed.

## How to interpret the results

- Run daily research only after receiving entitled files. Publications and
  strategy decisions have their own timestamps. A reported daily OPEN from
  the next eligible session is an after-the-fact premium proxy, not evidence
  the first session-open price was attainable. Prices, whole lots, fees and
  modeled debits remain separate. Missing marks, official settlement or
  expected sessions cannot be silently skipped or replaced with zero. Do not
  infer spread fills or add naked short strategies to cover a requested list.
- For live inspection, use the read-only Upstox path **on the owner's
  computer** once private credentials, acceptable usage/retention and
  instrument metadata are available. The UI can show the capability scope
  without taking raw quotes, account details or a token. The local token is
  not an instruction to enable any order adapter.
- Minimum first actual validation: permitted sample, dated NSE contract
  master and session calendar, and a private data-only run. Forward market
  validation still needs observations over time; the approved true-clock
  capture and comprehensive empirical study remain separate.
- Windows CI is not an authorized native installed WebView2, a provider
  session or the F01–F25 daily operational gate. This increment changes no
  broker order permissions.

### Owner-local next step (no credential transfer)

For an existing Upstox account, the [Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/)
is a read-only credential for Option Chain and market data; the provider says
those categories do not require a static IP. Generate or reuse it only in your
own Upstox Developer Apps session. If an old Analytics Token is already used
by another local app, check before generating a replacement. Use the private
local prompt in the capture tool and an owner-only non-synced folder outside
Git. Do not paste the token in chat, a command's arguments, a shared script,
browser storage or a repository setting.

Use a single chosen expiry to verify the first snapshot. Inspect only the
data-minimized summary for the state (no row values, raw response, IDs or token).
The browser summary viewer is not the owner-local collector.
Retain original timestamps only as documented. A data-only REST trial cannot
verify the installed Windows host or close the prospective operational ledger.

### Implemented entry points

- [Authorized UDiFF import and byte-exact replay](nse-fo-private-import.md)
- [Daily contract premium replay](monument-daily-options-replay.md): one or two
  selected long legs, whole-lot debit and fees, strict later-session OPEN
  proxy, close marks and unresolved exposures. The expiry settlement example
  is synthetic; no actual exchange exercise payout was tested.
- [Chronological daily proxy comparison](../research/validation/nifty-empirical/DAILY-BASELINE.md)
  and [EOD price/IV quality checks](monument-eod-mark-quality.md)
- [Private one-expiry Upstox REST capture](upstox-private-rest-chain.md) and
  [decoded V3 clock audit](upstox-feed-clock-audit.md)
- In Monument, open **Data access** to compare retained archive coverage with
  a data-minimized Upstox receipt. The import stays in the browser; it has no
  network upload, broker credential input, raw quote renderer or trade route.

The packaged synthetic daily artifacts test the algorithm and conservation
rules, not profitable signals or executable prices. The real local data and
native Windows acceptance
steps remain outstanding.

### Verification of this increment

- **111 focused engine tests passed** on the locked runtime across UDiFF
  import, local rights checks, exact replay, paired daily marks, mark
  quality, REST protection, decoded stream scope and retained continuity.
  Authentic file shapes were exercised with invented rows. The two-leg
  cash fixture reconciled ₹80 of modeled fees across entry and exit;
  neither mark represented an actual fill.
- **18 web/gateway regressions passed**, along with TypeScript and the
  production build. Chromium build `5a4d2ce7-3b9b-4119-9560-570e4aa710b7`
  checked retained EOD coverage, restoration of the chosen session,
  provider fixture receipt import, no upload, an unknown exchange clock,
  no authorization, and disabled execution.
- No new provider credentials, live market records, NSE use grant,
  native Windows launch, actual exchange exercise report or validated
  strategy returns were obtained. Do not treat this increment as
  operational promotion or proof that the full goal is complete.
