# NSE daily reference audit

Open **Research evidence → NSE session and price audit** to inspect 135 sessions from June 1 through December 11, 2026. Choose September–December for the earlier 70-session comparison. Changing windows returns to December 11. Each date shows both report acquisition times in UTC, scheduled settlement, a clearing notice and any identified ex-date event. The historical replay uses hypothetical receipt and payout clocks. Actual settlement, authenticated provider prices and prospective decisions remain unverified.

### When the closing auction started

The first warmup replay incorrectly assigned the 15:35 auction close to the 44 June and July sessions. The corrected replay uses the [normal equity schedule](https://www.nseindia.com/static/market-data/market-timings) of 09:15–15:30 IST for those dates. This is a historical reconstruction from the general schedule, with any session-specific interruptions unverified. The December decisions, first projected quantities and 14 simulated fills still reproduced the pinned summary.

The [May 29 rollout circular and annexures](https://archives.nseindia.com/content/circulars/CMTR74466.zip) establish August 3 as the start of the 15:15–15:35 closing auction. The [March operating guidance](https://archives.nseindia.com/content/circulars/CMTR73362.pdf) links applicability to derivatives availability. All ten stocks had a futures contract in each of the 21 August final reports. The August 3 security master timed out on three archive hosts. The resulting classification is inferred and does not prove that an auction matched on a particular day. The ETF remains on a 15:30 close. The November special session and December revision are documented below.

Add `--capture-auction` to the publisher replay once to acquire the [23 additional sources](../research/validation/nse-paper-reference/auction-receipts.json). Replaying offline verifies the receipts, the rule language and the August derivatives population. The UI shows the stock and ETF schedules separately. The publisher still requires a reviewed session reference for each group.

### Separate stock and ETF publisher checks

After the warmup capture below, run the [publisher replay](../research/validation/nse-paper-reference/publisher_warmup.py) with the original receipt cache and [identity archive](#identifier-changes-between-the-two-snapshots). The command checks the [saved terminal data](../research/validation/nse-paper-reference/publisher-warmup.json). For an independent acquisition use `--output outputs/verification/publisher-comparison.json` to keep its receipt times separate.

```powershell
& ./apps/engine/.venv/Scripts/python.exe research/validation/nse-paper-reference/publisher_warmup.py .data/flagship/reference-inputs/nse-reference-2026-12-07
```

The independent-format replay passes NSE press observations through the publisher's baseline verifier. The original ten-stock digest is `2c52a8a913fed7ac03ad65d29476e803890cdb77c7ee95ebd408f8dbfad8b770` for 6,750 fields. The ETF digest is `4e370ebd75b22fbf49f1dda259425733f1ad8e1b9fda9f1a75f9373c4812dc19` for 675. Each rejected an omitted session, an absent cash file in an isolated directory, a changed ending ISIN, a cutoff one microsecond before the last cash receipt and a one-paise revision. A cash receipt establishes availability of the historical report only. Both checks had zero authenticated FYERS observations.

To compare an authenticated archive, use identity_windows.py with `--recent` pointing at the source directory, `--extend --warmup`, `--portfolio stocks` or `--portfolio etf`, `--archive-id` and `--output`. Retain separate trading clocks. The browser check in `apps/web/scripts/verify-paper-costs.mjs --bonus` covers both windows, notice selection, latest-session recovery and reload at desktop and phone widths.

### Research adapter warmup

The [135-session replay](../research/validation/nse-paper-reference/warmup.py) extends the historical archive back to June 1. The [June](https://archives.nseindia.com/content/circulars/CMPT74047.pdf), [July](https://archives.nseindia.com/content/circulars/CMPT74512.pdf) and [August](https://archives.nseindia.com/content/circulars/CMPT75013.pdf) normal rolling annexures supply 65 sessions numbered 2026100 through 2026164. Together with the existing release the sequence reaches 2026234 on December 11. For ten stocks and Nifty BeES, the final cash and press files match on 7,425 OHLCV fields across 1,485 bars. Each cash report matches the ISIN and exchange token in the archived December 7 master. The earlier window checks cash and press files only. The earlier futures population remains unverified.

Run from the checkout with the original December 11 release cache. Add `--capture` once if the three calendars and 130 earlier cash and press files are missing. The [receipt manifest](../research/validation/nse-paper-reference/warmup-receipts.json) pins the original URLs, hashes, sizes and retrieval times. A new acquisition retains its own times. An alternate URL or different bytes need review.

```powershell
& ./apps/engine/.venv/Scripts/python.exe research/validation/nse-paper-reference/warmup.py .data/flagship/reference-inputs/nse-reference-2026-12-07
```

The [pinned result](../research/validation/nse-paper-reference/warmup-result.json) records eight earlier dividend notices and one buyback. First report means the earliest report seen in this window. The archive was acquired retrospectively. The test uses raw closes and no holdings before December. It infers neither earlier account entitlements nor actual credit times.

In a temporary paper store the research adapter refused 125 sessions and accepted 126. The capped rank stress case below now recomputes daily targets from each available prefix. On December 1 it projected three buys. A separate process reopened the pending ledger and simulated fills at the December 2 open. All nine decisions through December 11 matched independent ranks. Replacing closes with highs on the eight later sessions preserved the first decision. A decimal calculation used the 14 simulated fill quantities, raw opening prices, 3 basis points of slippage and 2 basis points of commission to check prices, fees, holdings, cash, unsettled proceeds and NAV. Daily balances agreed within half a paisa. The parent verified the event chain and archived inputs.

The exercise uses hypothetical receipt and payout times, a later symbol master and a local research configuration with no promotion decision. It checks software behavior only. No broker, authenticated FYERS feed, prospective activation or strategy approval is established.

### Historical ledger stress test

Run the [offline replay](../research/validation/nse-paper-reference/ledger_replay.py) from the checkout with the original private archive. It verifies the December 11 release before calculating targets, creates a temporary isolated ledger and compares its results to the [pinned summary](../research/validation/nse-paper-reference/ledger-result.json).

```powershell
& ./apps/engine/.venv/Scripts/python.exe research/validation/nse-paper-reference/ledger_replay.py .data/flagship/reference-inputs/nse-reference-2026-12-07
```

This retrospective exercise uses ten stocks and raw NSE closes. The research pipeline receives the exchange panel directly. The demo setting is local to the test and no vendor adapter runs. For 19 dates through December 2, an independent calculation ranks 20-session price ratios ending one session earlier. A percentile of at least 0.8 selects ranks 8 through 10. Equal sizing, a 15% cap, disabled regimes and a high 60% volatility target leave each selected stock at the cap. Replacing all seven subsequent closes with daily highs preserved the entire earlier weight history exactly.

The paper service uses the December 2 frozen allocation on December 3. The 70-session panel falls short of the research adapter's 126-session minimum. The test therefore exercises the allocation adapter and makes no claim of autonomous strategy qualification. With ₹100,000, 10 basis points commission and 5 basis points slippage, a new Python process reopened three pending purchases and executed 28 shares on December 4. A deliberately small participation limit of 0.0008% of previous volume forced the December 7 liquidation to leave one Asian Paints share. That share sold December 8. The exercise used observed volumes to construct the stress case and is unsuitable for evaluating performance.

The hypothetical receipt clock is five minutes after close. Scheduled settlement dates use a modeled 16:00 IST payout, after polling. Proceeds become visible on the following session's poll. A decimal calculation checked all seven fills, fees, remaining basis, NAV, cash and outstanding proceeds to within half a paisa. The ledger reached ₹99,698.58 settled cash on December 10 with zero shares and zero basis. Duplicate polls preserved state and the parent process verified the exported event chain and inputs. There are no actual provider receipts, account payouts or forward observations in this replay.

### Replay the December 11 extension

Use the original archived master and input directory. The extension writes separate receipt and output files. The capture command fetches missing public archives. Omit it for an offline replay after capture. Add `--extend` when checking an extended paper reference or FYERS history with run.py.

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
$sources = '.data/flagship/reference-inputs/nse-reference-2026-12-07'
$out = 'outputs/verification/nse-paper-reference'
$study = 'research/validation/nse-paper-reference'
& $py "$study/capture.py" $sources --extend
& $py "$study/run.py" $sources --output $out --extend --release-summary "$out/2026-12-11/summary.json"
foreach ($scope in @('stocks','research')) {
  & $py "$study/identity_windows.py" --portfolio $scope --recent $sources --extend --output $out
}
& $py "$study/replay.py" $sources --audit "$out/2026-12-11/audit.json" --portfolio-baseline cd44e9eeaa7365dce6a6f49d345cab86093710f4f5e43917da0f5f5fabbf926f --output "$out/2026-12-11/portfolio-reader-replay.json"
```

For the original receipts the ten-stock dated digest is `ab96219567b3e1ad386451d18b6d1e10fcbe5dfe11ff252c2232bc0c1cae076c`. The research digest above also includes the ETF. The press replay rejected a one-paise change to its December 11 close. The receipt hash includes acquisition times. A new capture requires separate review and a matching receipt manifest. The following sections retain the earlier verification scope.

On December 12, all three dates were checked through the local FES web server at widths of 1,440 and 390 pixels. Each selection showed its recorded time, and reloading restored the December 7 view. [Browser verification](../outputs/verification/nse-paper-reference/browser-http.json)

## Prices and identities

The four NSE Clearing monthly calendars contain 83 consecutive normal rolling settlement numbers from September through December. Final exchange files were available for all 66 scheduled sessions through December 7. For each session the audit joins the ten previously selected stocks and NIFTYBEES by symbol, EQ series, ISIN and exchange token. It checks the five OHLCV fields in the final cash report against the daily press report. Both reports come from NSE. All 3,630 comparisons matched. In 64 of the 726 bars the last traded price differed from the official close. The raw-price check uses the official close. [NSE daily reports](https://www.nseindia.in/all-reports) · [Price comparison code](../apps/engine/data/nse_bhavcopy.py)

Two current identifiers differ from the original December 2020 selection. Bajaj Finserv changed from INE918I01018 to INE918I01026 and Bajaj Finance from INE296A01024 to INE296A01032. The archived FYERS CSV and JSON carry December 7 row dates and agree with each of the 66 daily exchange files for these eleven securities. This verifies the mapping inside this window. The intervening instrument histories require separate dated corporate-action records. [Original selection](../research/validation/nse-momentum/protocol.json) · [Public FYERS symbol master](https://public.fyers.in/sym_details/NSE_CM.csv)

### Identifier changes between the two snapshots

In **Research evidence → NSE session and price audit**, choose a security and change **Disclosure cutoff**. The cash-file comparison is a fixed historical record. The cutoff applies to the later company report only. The original ex-date and report date both withhold the report. The next day reveals the retrospective facts. Python generates the [six views](../research/validation/nse-paper-reference/disclosure-views.json) and checks them during offline replay. The [browser check](../apps/web/scripts/verify-paper-costs.mjs) exercised both symbols at widths of 1440 and 390 pixels, including reset on reload.

The [bonus audit](../research/validation/nse-paper-reference/bonus.json) separately checks two later company disclosures. [Bajaj Finserv’s January 30, 2023 results, page 2](https://cms-assets.bajajfinserv.in/is/content/bajajfinance/bfs-q3-2022-23-financialspdf?fmt=pdf&scl=1) confirm September 15, 2022 allotment and September 22 listing. The [July 25, 2025 group release, page 2](https://cms-assets.bajajfinserv.in/is/content/bajajfinance/q1-bfs-press-release-2025-26pdf?fmt=pdf&scl=1) confirms June 17 issuance for Bajaj Finance. That release does not establish listing. The as-of check withholds these observations through the date of each report and leaves both account credit and sale availability unknown. Running with `--capture` adds the two issuer documents to older nine-file caches.

The [historical identity audit](../research/validation/nse-paper-reference/identity.json) compares four NSE notices with five archived cash files. Both actions changed the number of shares by a factor of ten. Keep separate fields for the trading identifier and the identifier printed in each report.

In **Research evidence → NSE identifier history**, choose **Identifier evidence**. The [engine lookup](../apps/engine/data/nse_identity.py) produces [three views](../research/validation/nse-paper-reference/identity-views.json) for each symbol. The reconstruction evaluates each session at midnight in India, assuming date-only sources become available the following day. The local receipt view uses the timestamps in the pinned archive. Neither document had reached this installation on those historical dates. The post-capture view shows both identifiers and flags the discrepancy only when both are available. The company disclosure selector is independent.

The lookup uses the formation ISIN as a stable internal key for these two histories. It rejects unverified sessions and future sessions, and defaults to actual receipt cutoffs. A lookup never changes prices, trade quantities or account balances. It cannot demonstrate continuous coverage between observations. Replaying the audit also checks the three views against the pinned receipt times, even when the downloaded copy has a later acquisition time.

| Security | Trade ex-date | Check against the cash files | Corporate action |
|---|---|---|---|
| Bajaj Finserv | [September 13, 2022](https://archives.nseindia.com/content/circulars/CML53597.pdf) | September 12 and 13 show the old ISIN. September 14 shows the new ISIN. The listing notice specifies September 13 for trades and September 14 for the formal change. | [Five shares per old share, then one bonus share per new share](https://archives.nseindia.com/content/circulars/FAOP53548.pdf) |
| Bajaj Finance | [June 16, 2025](https://nsearchives.nseindia.com/content/circulars/CML68472.pdf) | June 13 shows the old ISIN and June 16 the new one. | [Two shares per old share, then four bonus shares per new share](https://nsearchives.nseindia.com/content/circulars/FAOP68547.pdf) |

Run `& ./apps/engine/.venv/Scripts/python.exe research/validation/nse-paper-reference/identity.py` from the checkout with the original private cache. For an independent download append `--capture --store .data/identity-replay` with an empty destination. To replay offline keep the same store and omit `--capture`. Both the original cache and a fresh download reproduced the five EQ observations and two actions on December 12. All nine files matched their pinned SHA-256 hashes and sizes. Each cache retains separate retrieval times and exchange URLs. These observations do not determine when bonus units were credited or became sellable. The audit leaves original identifiers, strategy inputs and account balances unchanged.

## Session and settlement evidence

Each of the ten cash stocks had an NSE stock futures contract in each of the 66 daily derivatives reports. All ten carried the December 7 FYERS auction-eligibility flag. The daily ETF report identified NIFTYBEES and its Nifty 50 underlying throughout. On December 7 its FYERS master had no auction-eligibility flag and reported no futures. The original dated NSE security-master download timed out. Historical stock eligibility here uses the exchange's published derivatives criterion and observed futures. [NSE closing auction FAQ](https://archives.nseindia.com/web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf)

| Trade date | Continuous open IST | Stock auction confirmation ends IST | ETF continuous close IST | T+1 clearing date | Special clearing payout IST |
| --- | --- | --- | --- | --- | --- |
| Fri Nov 6 | 09:15 | 15:35 | 15:30 | Nov 9 | 15:30 |
| Sun Nov 8, Muhurat | 14:20 | 15:35 | 15:30 | Nov 9 | 21:00 |
| Mon Dec 7 | 09:15 | 15:45 | 15:30 | Dec 8 | No special payout verified |

December 7 was the first live session under the revised closing auction schedule. Prices could still be matching after the 15:40 end of order entry. The two November entries had distinct settlement numbers and payout times. A clearing date alone gives no broker cash-credit timestamp. The paper-reference checker compares the dated settlement schedule and the two specific payout lower bounds. Ordinary intraday credit availability requires additional evidence. [Go-live notice](https://archives.nseindia.com/content/circulars/CMTR77754.pdf) · [Muhurat trading times](https://archives.nseindia.com/content/circulars/CMTR76941.pdf) · [November clearing notice](https://archives.nseindia.com/content/circulars/CMPT77037.pdf) · [December settlement calendar](https://archives.nseindia.com/content/circulars/CMPT77281.pdf)

The exchange press files listed one in-scope corporate action. Asian Paints declared ₹5.75 per share, ex-dividend November 4. Four daily book-closure files listed it and the November 4 cash report marked the event. The October 29 board filing gives November 13 as the earliest payment date. An account can carry the receivable until its payment time is established. The archive gives no coverage assurance beyond December 7. [Issuer filing](https://archives.nseindia.com/corporate/ASIANPAINT_29102026140936_OutcomeofBM29102026signed.pdf)

## Reproduce the audit

From the project root, the following commands verify the private source hashes and run the comparison. The first command also acquires any missing files. Keep the original local archive for exact replay because FYERS rotates its public master. The audit retains URLs, acquisition times, response sizes and SHA-256 digests for 211 source files. The source-only result contains zero forward observations. [Capture](../research/validation/nse-paper-reference/capture.py) · [Audit and paper-reference checks](../research/validation/nse-paper-reference/run.py)

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
$sources = '.data/flagship/reference-inputs/nse-reference-2026-12-07'
$output = 'outputs/verification/nse-paper-reference'
& $py research/validation/nse-paper-reference/capture.py $sources
& $py research/validation/nse-paper-reference/run.py $sources --output $output
```

The generated `history-reference.json` retains the historical study contract. The [17 December 2026 provider review](monument-chain.md#provider-review-on-17-december-2026) supersedes the earlier FYERS capture procedure. The publisher and research loader refuse the reviewed provider for this use. The historical verifier compares sessions, instruments and each OHLCV field with the exchange baseline and records discrepancies. Keep earlier records for audit. Use the synthetic comparison tests in the [engine test suite](../apps/engine/tests/test_fyers_daily_feed.py).

Pass `--paper-reference <path>` to the audit to check a proposed paper file against the elapsed slice. The check covers the selected instruments’ identifiers, all 66 session dates, opening and closing times, clearing dates, the two special payout bounds and the dividend. The current daily feed contract uses one close across its symbols. The ten stocks can share the auction close. The ETF needs its own daily session convention. Readiness also requires current corporate-action coverage, independently established executable units, a qualifying frozen strategy and timely provider observations. [Paper account requirements](paper-trading.md) · [Historical strategy result](nse-momentum-reference.md)

### Enforce the baseline during publication

For the two historical ISIN transitions, generate one dated baseline per security from the verified circulars and reports. This command needs the identity cache described above. It makes no network requests.

```powershell
& ./apps/engine/.venv/Scripts/python.exe research/validation/nse-paper-reference/identity_windows.py --output outputs/verification
```

The [window builder](../research/validation/nse-paper-reference/identity_windows.py) prints the SHA-256 of each manifest stored under `.data/nse-identity`. Add `--archive-id <id>` to check a stored FYERS history covering the relevant sessions. Each included transition requires the entire window. The report retains mismatches, both ISINs, the stable formation key, hashes and counts of unchecked sessions and unrelated symbols. A mismatch produces a nonzero exit after saving the report. Without an archive, the two windows contain 15 and 10 raw NSE fields respectively and no provider comparison.

For a single-security paper reference use its printed manifest digest as `raw_price_baseline_sha256` and the same identity store as `--nse-source-directory`. The dated format requires the full reference universe to match the manifest. Each official file is checked against its own reported identifier. The reference ISIN must match the final trading identifier in the window. The publisher requires a split and a separate bonus exactly once at the ex-date opening, rejects a combined factor and leaves raw OHLCV unchanged. A listing alone never releases bonus inventory. These windows establish neither trading continuity outside the sampled dates nor sufficient warmup for a strategy.

### Portfolio baselines

Use `--portfolio stocks` for the ten-stock roster or `--portfolio research` to include NIFTYBEES. The portfolio format verifies every selected EQ row, preserves the initial identifier as a stable key, checks successive notice links and compares the complete set of split and bonus actions against the paper reference. For securities without an effective notice the file ISIN remains available and the trading ISIN is null. For changed securities the trading identifier follows the latest applicable reviewed notice. This does not prove that all intervening events were captured.

The three windows are independent. The two transition windows contain three and two sessions respectively. Add `--recent` with the pinned audit directory to use the 66 sessions through December 7 instead. This copies the four verified notices into that local cache and adds a content-addressed manifest. The ten-stock run read 250 fields across the two transitions and 3,300 in the recent window. Adding the ETF gave 275 and 3,630 respectively. These counts overlap.

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
$sources = '.data/flagship/reference-inputs/nse-reference-2026-12-07'
$out = 'outputs/verification/nse-paper-reference'
foreach ($scope in @('stocks','research')) {
  & $py research/validation/nse-paper-reference/identity_windows.py --portfolio $scope --output $out
  & $py research/validation/nse-paper-reference/identity_windows.py --portfolio $scope --recent $sources --output $out
}
& $py research/validation/nse-paper-reference/replay.py $sources --audit "$out/audit.json" --portfolio-baseline 5ffba9283db0abe22fc75a43a26c0eefa9be8c44526b3b053a3a11412d9cab2a --output "$out/portfolio-reader-replay.json"
```

The final command uses the research manifest from the original pinned receipts. The independent press format matched 726 bars and the one-paise negative control failed as intended. The corresponding stock-only manifest is `9bd27b3d670cc32e95d0409cfa3945548644101559329bb4be87f977d612e3c8`. Use the digest from your own run if acquisition timestamps differ. When comparing an archive, supply the complete date window and the matching ending identifiers. An archive carrying a later identifier cannot establish the earlier mapping by itself. The paper publisher still needs the calendar, dividend review and current data checks.

### Existing 66-session baseline

A test reference can set `raw_price_baseline_sha256` to the digest in the audit result. Before replacement the [offline publisher exercise](../apps/engine/tests/test_fyers_daily_feed.py) verifies the manifest and referenced files and compares the five fields for each selected symbol and date in the pinned window. A deployment retains its feed identity. Later coverage needs separate evidence. The production FYERS path is restricted.

The December 12 offline replay passed all 3,630 field comparisons using daily NSE press reports as publisher input. Increasing the December 7 NIFTYBEES close by ₹0.01 caused the publisher check to reject that specific instrument, date and field. A separate publication test verified that failed checks preserve the previous feed. The 33 focused tests covered 52 of 52 branch exits in the NSE reader and 76 of 80 in the FYERS publisher. A later price outside the pinned window receives no baseline verification. [Replay result](../outputs/verification/nse-paper-reference/publisher-replay.json) · [Coverage report](../outputs/verification/nse-paper-reference/publisher-coverage.json) · [Replay implementation](../research/validation/nse-paper-reference/replay.py)

```powershell
& $py research/validation/nse-paper-reference/replay.py $sources --audit "$output/audit.json" --output "$output/publisher-replay.json"
```

### Bajaj Finance bonus admission on 18 June 2025

A [separate six-source audit](../research/validation/nse-paper-reference/bonus-admission-2025.json) resolves the listing question left open by the July issuer report. The [10 June notice](https://archives.nseindia.com/content/circulars/CML68455.pdf) schedules 18 June admission but names the earlier ISIN in its annexure. The [11 June correction](https://archives.nseindia.com/content/circulars/CML68469.pdf) connects that notice to the [subdivision and ISIN change](https://archives.nseindia.com/content/circulars/CML68472.pdf). The corrected identifier is INE296A01032.

The [issuer filing](https://archives.nseindia.com/corporate/BAJFINANCE_17062025163606_SEIntimation_Bonus_Allotment_June2025.pdf) reports allotment of 4,971,429,216 units on 17 June. The size reconciles to both the original exchange range and the four-for-one ratio. The [17 June](https://archives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_20250617_F_0000.csv.zip) and [18 June](https://archives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_20250618_F_0000.csv.zip) EQ rows use the corrected identifier. Neither establishes a particular account’s credit or authority to sell. The original five-session study and disclosure views remain intact.

In Research evidence, choose **BAJFINANCE** and **After archive capture** under identifier evidence. Use **Admission cutoff** to compare the original notice, correction, filing, effective listing and dated cash reports. Date-only reconstruction makes each document visible the following Indian calendar day. Actual local receipts first occurred in December 2026. On the June 2025 local view the archive is empty. None of these views creates a bonus release.

From the repository root with the original private cache, run the following commands.

```powershell
$py = (Resolve-Path apps/engine/.venv/Scripts/python.exe).Path
$study = 'research/validation/nse-paper-reference'
& $py "$study/bonus_admission.py"
& $py -m pytest -q "$study/test_identity.py" "$study/test_reference.py" "$study/test_admission.py"
```

For an authorized new acquisition use `--capture --store FRESH_DIRECTORY`. Replay checks the pinned URLs, sizes, hashes and event terms. Pass `--output NEW_FILE` to retain the new receipt clock separately. The original-byte test requires the pinned private input directory `.data/nse-identity/bonus-2025-06-18-v1`. The other controls can use the published derived record alone.

### Closing-auction field validation on 14 December 2026

The [field check](../research/validation/nse-paper-reference/auction_field.py) verified Annexure A in the [NSE file-format circular](https://archives.nseindia.com/content/circulars/CMTR73845.zip). The revised MII security file uses column 24, `ElgbltyClsgAuctnSsn`, for the auction flag. Its predecessor referred to a different market. Zero and one only have their intended meaning with the revised field identity. [Definition and receipt](../research/validation/nse-paper-reference/auction-field.json)

The three archive hosts timed out on `NSE_CM_security_03082026.csv.gz`. The local check `apps/engine/.venv/Scripts/python.exe research/validation/nse-paper-reference/auction_field.py` verifies the field definition alone. It does not change the 44 earlier normal closes or establish the eligibility of any individual security. The next proof requires a permitted dated copy, per-symbol and ISIN reconciliation against the original cohort and ETF, and a comparison with the futures-based inference.
