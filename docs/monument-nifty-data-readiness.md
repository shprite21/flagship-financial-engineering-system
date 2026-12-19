# NIFTY data and paper readiness

## What can proceed without data

Use the synthetic workspaces and local research CLIs for invariant tests. Treat
the frozen decision, ranked alternatives, hypothetical outcome, scenario
distribution, simulated fill, and actual broker acknowledgment as different
records. Neither a deterministic synthetic test nor an order-book reconstruction
proves an executable after-cost edge.

## Two research tracks, not interchangeable

1. **Historical exchange-clock replay.** The NSE Data & Analytics
   [historical order and trade specification](https://nsearchives.nseindia.com/web/mediaattachment/2026-05/NSE_Hist_Order_Trade_Data_1.18_20260518122214.pdf)
   describes timestamped derivatives order-book events. Confirm point-in-time
   contract master, recoverable two-sided books, sequence/gap reset behavior,
   strike/expiry, valid lot/tick, and synchronized index/futures data in a small
   authorized sample. Exchange messages do not give this terminal's original
   client receipt clock. Apply explicitly assumed latency and never relabel an
   inferred receipt as an observation. This track is conditional on validating
   the licensed format; there is no new native NSE decoder or approved sample.
2. **Prospective receipt-clock study.** Collect authorized source/exchange event
   time and actual local receipt time together, a calibrated clock, feed epoch
   and sequence, bid/ask and both sizes, status/gap markers, and instrument
   metadata at each cutoff. Freeze the signal before observing the exit. A
   forward study requires an independently registered protocol and authorized
   sample. If a feed provides only a sampled chain or OHLCV, do not use it to
   establish the first fill-eligible quote or exit liquidity.

A possibly lower-cost route is to check eligibility under the
[NSE Data Sharing & Usage Policy, §5](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/NSE_Data_Sharing%26Usage_Policy.pdf).
The policy describes a conditional historical-data trial for prospective or new
clients in the requested market/segment, not automatic access. Confirm current
eligibility, retention, private usage, paper, publication of derived aggregate
results, and storage location in writing before taking delivery. For a normal
subscription, check the relevant agreement instead. Do not put raw quotes,
contracts granting rights, or broker credentials in GitHub.

FYERS [API terms, §§11–12](https://fyers.in/terms-and-conditions-api) restrict data
use, including paper/virtual trading, and the repository's fail-closed provider
policy is unchanged. The [FYERS retail API notice](https://fyers.in/notice-board/new-sebi-framework-for-retail-algo-trading-from-april-01-2026)
and [SEBI circular](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html)
are separate from market-data permissions. A registered static IP, compliant
application, or data-only login does not grant research, replay or simulation
rights. No provider account or data subscription has been opened.

## Evidence needed to close the gate

- Written source-use approval, independent of the incoming manifest; coverage,
  exchange sessions and reason-coded gaps evidenced on a sample.
- Replay verification of opening snapshots, instrument changes, disconnects,
  stale/crossed/wide books, sizes and valid trading hours. For prospective paper,
  obtain specific rights for simulated orders and test reconciliation, rejects,
  partial fills, order identity and restart behavior without touching real orders.
- Common chronological opportunity universe, frozen costs and baselines, sealed
  validation, and an independent forward result with omissions and risks reported.
- Installed Windows workstation smoke test and human security/compliance approval.
  GitHub CI and synthetic private Chromium tests are not substitutes.

## Selected-source checkpoint (19 December 2026)

See [permitted NSE UDiFF daily history and private Upstox](monument-nse-upstox-data-paths.md).
This adds separately bounded local paths for daily premiums, read-only
REST chains and streaming clock diagnostics. It does not confer data
rights, CLI access for a third party, approved real quote evidence, or
paper/live activation. Upstox private use is governed by its distinctions
for retention and non-redistribution; the NSE website is not scraped.
