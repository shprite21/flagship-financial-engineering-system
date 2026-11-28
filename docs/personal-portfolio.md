# Personal portfolio

Open **Manage → Personal portfolio** in the local Flagship Financial Engineering System. The module reconstructs dated investments in INR. The account boundary includes the broker cash account, covered demat accounts and the specified fund folios. The external bank account sits outside that boundary. The module operates offline from downloaded reports.

## Start on Windows

From the checkout root, run `./start-flagship.ps1` in PowerShell and open [the personal portfolio](http://127.0.0.1:5273/?page=Personal%20portfolio). A fresh checkout needs the Python environment and web dependencies described in the [root README](../README.md). Existing terminals need a restart to load the new Python router.

## First historical import

1. Open **Transactions and Reconciliation**. Choose a staged preview under **Saved batches**, or choose **Statement file**. Select its worksheet and actual header row. CSV uses UTF-8. XLSX reads standard worksheet cells and Excel dates. Formula cells require observed values for numeric fields. Each upload supports 3.5 MB, 32 MB of expanded workbook parts, 40,000 worksheet rows and 100 columns. Split large files by period.
2. Confirm the account boundary and statement date. The order-history date range describes coverage. A holdings statement needs its own observation date. Use a dated opening cash balance or opening lots when earlier transactions are absent. Leave missing acquisition basis blank. Retain the later independent statement as a check.
3. Review recognised columns, or map a contract-note, CAS or AMC export by hand. Each confirmed purchase needs an exact ISIN, scheme code or full scheme name including plan and option. An exact plan name and AMFI code are different ledger identifiers. Use the same identifier on marks and transactions. A detailed CAS supplies folios when the Groww order history omits them.
4. Review the fund payment account. A bank-funded purchase or SIP creates an external contribution and acquires fractional units. A redemption straight to the bank withdraws the proceeds. A dividend paid to the bank records investment income and an external withdrawal. Broker-funded flows use broker cash.
5. Select **Preview rows**. Expand a row to see its source cells. Use **Column mappings and row corrections** for mixed records. For example, `{"18":{"kind":"dividend","instrument":"SYN-A","funding":"bank","amount":"25"}}` attributes row 18 of a mapped file to the identified holding. Enter overrides only when independent evidence supports them. Native profiles apply their report semantics after mapping. Select **mapped** or **transcribed** for a different economic interpretation.
6. Select **Confirm batch**. The persisted receipt distinguishes accepted, matched, deferred and rejected rows. Reopening a receipt or confirming it twice preserves the balances. Resolve deferred rows by previewing the source again with the corrected mapping, identifiers or funding decision. The original source and receipt remain available.
7. Import a same-date independent snapshot, marks and benchmark levels. In **Overview**, a blank NAV means the ledger lacks a covered account or a mark for at least one position. **Holdings and Allocation** identifies the affected holding and last marked date. **Performance** includes the earliest supported dates and reasons for unavailable metrics.

### Supported evidence

| Source | Processing and role |
| --- | --- |
| Groww stock orders | Native layout. Executed orders provide provisional aggregate economics. Other statuses remain order evidence. Exchange order references link contract-note or API fills. |
| Groww client fund ledger | Native layout. Receipt credits and payment debits are proposed external cash flows. Check them against the bank. Bill rows supply posting evidence. Unexplained journal vouchers need classification. The within-day balance chain identifies closing cash when ordering is unambiguous. |
| Stock, ETF and fund holdings | Native dated snapshots with quantities, folio and reported value. Use **opening** only when the source establishes the chosen opening date. |
| Groww fund order history | Native scheme, units, NAV, amount, transaction and date. Confirm funding and exact identity. Missing plan or option requires review. |
| Groww stock P&L | Native reference archive for comparing broker-reported lots and summaries. Each source row is available through the receipt. |
| Detailed CAS, AMC/depository statement and contract-note fills | Map CSV or XLSX. Include closed folios, execution IDs, gross amounts, fees, taxes and allotment or settlement dates as applicable. |
| PDF evidence | Use the [transcription template](templates/personal-portfolio-transcription.csv) locally. Retain the PDF privately and use its document/page/line reference. The transcribed CSV bytes, row and mapping version become ledger provenance. |
| Market data | Import unadjusted closes or NAVs as `mark`. Use `return_level` for separate split/distribution-consistent research levels. `published` accepts an ISO timestamp with offset. Use exact scheme codes with AMFI or the historic NAV export. |
| Benchmarks | Native **Total returns Index Values** CSV from NSE Indices, or mapped `benchmark` records. Use the gross total-return column for NIFTY 50 TRI or NIFTY 500 TRI. Label other nominal series `price`. Record the source and series convention in the file. [NSE Indices historical reports](https://www.niftyindices.com/reports/historical-data) |

The optional local staging command archives files without confirming them. From `apps/engine` run `.\.venv\Scripts\python.exe -m personal_portfolio stage 'C:\path\to\statement.xlsx'`. Dated Groww filenames supply a suggested statement date. The saved batch can be reopened and remapped in the terminal.

## Investigate a difference

### Rebuild a staged Groww account

From `apps/engine`, use the local Python environment to run these commands after staging the native reports. Choose the funding account and bank-transfer classification from the owner's evidence.

```powershell
.\.venv\Scripts\python.exe -m personal_portfolio reconstruct --funding bank --bank-transfers
.\.venv\Scripts\python.exe -m personal_portfolio backfill YYYY-MM-DD YYYY-MM-DD
.\.venv\Scripts\python.exe -m personal_portfolio audit
```

The rebuild reuses file hashes and receipts, retains identical transactions on distinct source rows, and stores the inferred lot events with worksheet references. Cash controls follow the posted debit/credit sequence. Account cash uses settlement dates and carries outstanding bills separately. Reported aggregate charges provide a reconciliation control. Unclassified cash postings and lot discrepancies remain in the private audit.

Daily wealth requires a current mark and covered units for every position. A complete dated holdings statement can establish that day's sleeve even while earlier acquisitions remain unresolved. The engine performs transaction-based reconciliation before applying this anchor. The listed sleeve uses detailed open-lot basis when its units agree. Fund order quantities retain their source precision. A bank purchase contributes capital at the fund boundary.

The private market archive records source bytes and hashes for historic NSE and BSE exchange reports, AMFI NAVs and NIFTY total-return levels. Listed-security research chains raw closes with identifiable cash dividends on the ex-date. An unhandled action, missing exchange price or missing corporate-action report interrupts the chain. A research workbench requires a continuous common window. Growth-plan NAVs support retrospective risk calculations. A strategy decision using fund units requires publication evidence at the decision close.

In **Research**, select holdings and open the corresponding Flagship workbench. The private result includes a frozen INR portfolio snapshot, calculation settings and history identity. The risk study uses the whole account and residual cash. Regime and cointegration studies describe a basket selected on the snapshot date. Options studies use an observed spot and editable hypothetical contract assumptions. Saved results link back to their original portfolio inputs. Source bytes, broker observations and reports stay in the ignored personal data directory.

Start with the account, date, measure and covered folios in the reconciliation table. Read the expected balance, observed balance, difference and tolerance. Quantities use an absolute tolerance of 0.000001 unit and currency uses ₹0.01 by default. A mapped `tolerance` overrides the default in the measure's units.

- **Cash**. Compare bank receipts, withdrawals, dividends, fees and voucher references. A trade changes units on execution and creates a net payable or receivable until its posting date. Missing settlement dates use trade-date cash and appear in the quality notes. A summary bill or `charge_summary` is corroborating evidence. Detailed fees enter the ledger once.
- **Units**. Compare execution references and partial fills, exact scheme plan and option, folio, opening units, transfer and corporate-action dates. A split row supplies the new-to-old ratio and a bonus row supplies the incremental units. Pre-action marks expire at the action. Covered transfers use one paired event with a named counterparty and carry the FIFO lots across.
- **Valuation**. Import a same-date independent close or scheme NAV. The report displays price coverage and stale marks. Fund-level totals can be compared across folios while the per-folio reconstruction awaits detailed evidence.
- **Correction**. Import a `reversal` referencing the event ID from its receipt, then import its replacement with supported economic data. Earlier private reports remain reproducible. A later statement can disagree with the ledger indefinitely.

FIFO realised trading gains and open-lot P&L use gross acquisition prices. Costs are expensed separately in the account bridge. Moving average cost has its own column. An opening with unknown basis can support valued holdings while its lifetime P&L is unavailable. Cash-flow performance begins at a supported valuation. The benchmark comparator invests the same dated external cash at the close, carrying non-trading-day flows to the next eligible close. Multiple XIRR solutions or an unavailable ending valuation produce a reason. A daily constant-weight policy blend accepts fractional weights for confirmed benchmark series, for example `{"NIFTY 50 TRI":0.6,"Debt TRI":0.4}`.

## Risk and research inputs

In **Performance → Comparison scope**, **Whole account** uses actual external contributions and withdrawals. **Equity sleeve** uses direct shares and wrappers classified as equity at the time. Its benchmark receives the sleeve's purchases and instrument costs, and releases its sales proceeds and income. Mixed funds and unassigned fees remain in the whole-account view. Reclassifying an already-held investment establishes a new dated comparison base. The equity sleeve has an independent NIFTY 50 TRI / NIFTY 500 TRI selector.

Use effective dates and publication timestamps on `classification` and `disclosure` rows. Classifications accept wrapper, sector, market_cap and asset_class. Each disclosure row supplies a parent instrument, underlying and fractional weight. Include the complete vintage when updating a fund disclosure. Direct holdings and nested fund investments are counted against total account NAV. Sector shares of classified equity have their own denominator.

Import `factor` records with a dated decimal return in `amount`. Name the instrument `market` for market beta; additional series can identify momentum, size, volatility or sector proxies. Import `session` rows for the complete exchange-session grid outside verified calendar coverage. Unknown scheme NAV publication times support retrospective valuations; close-time forecasts require evidence the marks were known at the decision close.

Risk options in **Research** accept `window`, `max_weight`, `shrinkage`, `fee_bps`, `target_volatility`, `group_limits` and `shocks`. For example, the following inputs cap each security at 60%, cap equity exposure at 80% when classified, and shock the technology sector by 15%.

```json
{"max_weight":0.6,"group_limits":[{"dimension":"asset_class","label":"Equity","maximum":0.8}],"shocks":[{"kind":"sector","target":"Technology","change":-0.15}]}
```

Current-basket losses, observed historical account losses and one-period scenario P&L have separate outputs. The 95% and 99% empirical tails require at least 100 and 500 common observations respectively. Component volatility is signed. Estimation and optimiser outputs include constraints, coverage and residual cash. For a hypothetical execution, supply `execution.sessions`, `decision_prices`, `execution_prices` keyed by session and `settled_cash` inside the execution object. The first eligible subsequent session prices the frozen units. Whole shares and fund-unit precision apply; sale proceeds remain unsettled.

Use `tag` records to assign actual activity by account, instrument and optional folio. A prospective assignment requires a confirmed `strategy_definition` with a tag, version reference and definition text. Link the assignment by the same reference, tag and frozen date. Attribution starts after both records were frozen and entered. Discretionary and unassigned actual P&L appear separately. Each sleeve's daily capital equals its previous closing value plus its gross same-day purchases. Annualized diagnostics and the forecast study report their sample size and date range.

## Read-only sync

File imports require no subscription. For optional API access, enter the token in the local PowerShell process before starting the terminal. These commands avoid placing it in command history.

```powershell
$growwSecret = Read-Host 'Groww access token' -AsSecureString
$env:GROWW_ACCESS_TOKEN = [System.Net.NetworkCredential]::new('', $growwSecret).Password
try { .\start-flagship.ps1 } finally { Remove-Item Env:GROWW_ACCESS_TOKEN -ErrorAction SilentlyContinue }
```

Use **Sync current session** or opt into the after-close archive while the local backend runs. The adapter restricts requests to official Groww GET endpoints for holdings, positions, daily orders, order fills, candles and the existing quote adapter. Tokens expire; restart with renewed authorization if required. A session completes only after the archive cutoff and successful retrieval and validation of all required pages. A partial attempt remains visible. Use reports to backfill missed sessions and to confirm charges and settlement. **Review archive** creates an import preview. AMFI retrieval sends public date windows and locally selects the scheme. [Groww authentication](https://groww.in/trade-api/docs/curl) · [Holdings and positions](https://groww.in/trade-api/docs/curl/portfolio) · [Orders and fills](https://groww.in/trade-api/docs/curl/orders) · [Candles](https://groww.in/trade-api/docs/curl/backtesting) · [AMFI NAV history](https://www.amfiindia.com/net-asset-value/nav-download)

## Reproduce and export

**Research → Save research report** creates a new private snapshot. Download its Markdown, JSON and replay manifest into a private folder. Run the following from `apps/engine` to recompute every figure against the frozen inputs and result fingerprint.

```powershell
.\.venv\Scripts\python.exe -m personal_portfolio reproduce 'C:\private\personal-manifest.json'
```

The shareable [synthetic MFE study](../research/personal-portfolio/README.md) has its own seed, frozen changing basket, paired loss ledger, HAC interval and reproduction command. The actual-account forecast series is a retrospective walk-forward evaluation. Both models use exactly the same trailing returns and dated closing weights. Later trades leave the frozen basket unchanged.

## Architecture

The historical reconstruction, dated equity sleeve and whole-account policy blend are separate calculations. Missing historical closes and independent cash balances remain data gaps. When a contract note adds fees or settlement to a matched fill, the compatible fields enrich that fill only after confirmation. Its original record and every corroborating source row remain in the archive.

| Layer | Files and responsibility |
| --- | --- |
| Terminal | `apps/web/components/terminal.tsx` mounts the six sections. `components/flagship/personal-portfolio.tsx`, `personal-import.tsx` and `personal-portfolio.css` render imports, dated balances, charts, analyses and exports. Private state stays in component memory. |
| Gateway | `apps/gateway/engine.mjs` enforces bounded JSON uploads, forwards the private engine token, and disables caching. Existing origin, host and loopback guards apply. |
| Engine | `apps/engine/flagship_api.py` mounts `personal_portfolio/api.py` and the archive lifecycle. The existing bounded research executor runs analyses. |
| Private ledger | `imports.py`, `store.py`, `account.py`, `sync.py` and `amfi.py` retain bytes, mappings, immutable economic rows, private archive pages and transaction outcomes in ignored `.data/personal-portfolio/`. Orders, fills and snapshots have separate record types and accounting rules. |
| Analysis and replay | `performance.py`, `risk.py`, `study.py`, `service.py` and `__main__.py` calculate, freeze and replay experiments. `apps/engine/tests/test_personal_*.py`, the gateway portfolio tests and the synthetic browser acceptance script cover these paths. |

## Verification and owner handover

The flat-market fixture starts with ₹10,000 and buys 40 shares at ₹100 with a ₹10 fee. Independent controls give ₹5,990 cash and ₹9,990 NAV. A second deposit of ₹5,000 takes NAV to ₹14,990, inception investment P&L to −₹10 and linked TWR to −0.10%. The cash-flow-matched flat benchmark ends at ₹15,000.

The browser acceptance uses a separate synthetic stock, ETF and fractional-fund account in a fresh private directory. It confirms three source batches, verifies all nine closing comparisons, and opens each of the six sections. Closing cash is ₹10,630 and NAV is ₹14,990. It restarts the engine, imports a conflicting cash statement, and verifies that the ₹1 difference survives in the private report. It downloads Markdown, JSON and a versioned manifest and reproduces the saved result in a separate Python process. This fixture scores 99 paired variance forecasts. The separate shareable study scores 260.

| Verification | Observed outcome |
| --- | --- |
| Portfolio Python tests | 55 passed, covering accounting, import, API, NAV, performance, risk and forecast invariants. |
| Web and gateway suites | 67 web tests passed, including the 16 quant tests. All 41 gateway tests passed. |
| TypeScript and production build | Type checking and the npm production build passed. This workstation invoked the installed npm CLI through Node. |
| Desktop browser acceptance | Headless Microsoft Edge completed the isolated UI → gateway → engine → restart → report workflow. |
| Full repository verification | The Python phase recorded 439 passes and five failures. Windows Application Control returned WinError 4551 for four native economy tests and one C++ options-reference test. The script stopped at that gate. The web, gateway, TypeScript and build checks above ran separately. |

From the checkout root in PowerShell, these commands reproduce the checks. The browser script accepts an installed Playwright module via `Q_PLAYWRIGHT_MODULE`. On this workstation it used the bundled module at `$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright`.

```powershell
Push-Location apps/engine
$tests = Get-ChildItem tests -Filter 'test_personal_*.py' | Select-Object -ExpandProperty FullName
$base = Join-Path '../../outputs/verification/temp' ([guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m pytest @tests --basetemp $base -o addopts='' -q --tb=short
Pop-Location
node --test apps/gateway/tests/*.test.mjs
Push-Location apps/web
node --test tests/quant.test.mjs
node --test tests/*.test.mjs
node node_modules/typescript/bin/tsc --noEmit --incremental false
npm run build
node scripts/verify-personal-portfolio.mjs
Pop-Location
.\apps\engine\.venv\Scripts\python.exe research/personal-portfolio/reproduce.py --manifest research/personal-portfolio/example/manifest.json
.\verify-v2.ps1
```

The ten supplied Groww workbooks were staged for private review. Owner verification starts with the payment account for fund orders, exact schemes and folios, unidentified vouchers, opening holdings and contract-note charges. Compare each dated statement against its own coverage before interpreting household wealth. A real Groww token, subscription entitlements and live provider responses remain owner-side checks. The development sync tests used controlled responses.
