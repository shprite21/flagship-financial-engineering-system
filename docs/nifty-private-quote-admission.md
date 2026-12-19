# Local NIFTY quote preflight

From `apps/engine` in the locked engine environment:

```powershell
python -m data.nifty_quote_admission "C:\private-research\nifty-quote-bundle"
```

This is a read-only preflight before any provider integration. It performs no external data access,
stream subscription, strategy work, export, database publication or order. It returns aggregate
counts and stable reason codes; it does not show quotes, contract IDs, file paths or secrets.
Use a private, non-synced local directory. Filesystem permissions and remote mount detection are
the caller's responsibility; obvious UNC paths and direct symlink files are not accepted.

| Exit | Meaning |
| --- | --- |
| 0 | A caller-labelled synthetic fixture passed the structural and quote quality checks. |
| 2 | Input invalid, inconsistent or unavailable; nothing was admitted. |
| 3 | The bundle is blocked by quote quality, source policy or unavailable authorization. A valid external bundle still gets this result. |

`content_verified` means file identities and tested structural invariants, not an authenticated
provider receipt or independent evidence of data rights. A synthetic-format pass is not the
same as identifying a published [built-in Monument fixture](monument-quote-admission.md).
Both checks keep `market_research=blocked`, `signal=NO SIGNAL` and `execution=disabled`.

## File contract

Use only these fixed filenames. JSON is UTF-8 without duplicate keys. Each manifest input records
the byte count and SHA-256 of the *exact* file bytes; the verifier uses those bytes rather than
the producer's normalized interpretation. Unknown fields are rejected.

- **`manifest.json`**: version 1, classification, provider, NSE/NSE-FO/NIFTY50-options scope, clocks,
  exclusive event-end and inclusive receipt cutoff, quote count, normalizer version and digests of
  source format, calendar, master and private capture evidence. The typed rights record declares
  the purpose and interval, the agreement/evidence digest and `shared_export=false`. No agreement,
  raw credentials, trading account IDs or tokens belong in this folder.
- **`calendar.json`**: JSON array of the captured dated session schedule. A session date is the
  exchange date in IST; open/close and point-in-time availability use UTC. There is no hardcoded
  assumption about standard hours, holidays or special sessions. Each declared session in the
  window must have at least one receipt. This does not establish end-to-end market coverage.
- **`instruments.json`**: JSON array of dated European cash-settled INR CE/PE contracts. Strike and
  tick are integer paise; displayed sizes and lots use underlying units. The cash multiplier is
  separate. Use the SHA-256 of the canonical typed terms (including the source digest) as the
  `version_id`. Overlapping effective **and** knowledge intervals for one ID or the same strike,
  side and expiry are rejected. At the exact expiry/last-trade/known-until boundary the version
  may no longer supply a receipt.
- **`quotes.ndjson`**: one normalized L1 receipt per line. Bid and ask are integer multiples of
  the pinned tick, not raw floats. The one-based local sequence across this export is contiguous
  and receipt-ordered; provider clock reversals for the same instrument are rejected.
  A row must be inside the effective session and instrument intervals and have
  `event <= received <= cutoff`; the last tradable instant and session close are exclusive.
  Missing/locked/crossed books, less than one lot on either displayed side, or a receipt delay
  above the fixed 3-second test guard block the bundle and are counted separately. The guard is
  not a validated latency target. The quote file streams with an 8 KiB line, 128 MiB, and 200,000-row
  ceiling. A local normalized sequence cannot prove that the upstream feed transmitted all
  packets or that conversion from raw values preserved tick and unit semantics.

The [typed definitions](../apps/engine/data/nifty_quote_admission.py) and
[deterministic test bundle](../apps/engine/tests/test_nifty_quote_admission.py) specify the exact
field names and runnable examples. No market data or market-ready fixture is included.

## Remaining external-data blockers

- **FYERS:** the existing [technical-tool/paper use restriction](https://fyers.in/terms-and-conditions-api)
  is checked before opening the data files. No prior archive, paid tier or self-described
  permission can bypass it in this workflow.
- **Upstox:** the [current chain schema](https://upstox.com/developer/api-documentation/get-pc-option-chain/)
  documents bid, ask and sizes. [Expired history](https://upstox.com/developer/api-documentation/get-expired-historical-candle-data/)
  is candle/OI data, not a historical two-sided book. The [usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/)
  describes private local use, not public sharing. Account-specific scope, event-time and packet
  integrity, licensed storage and retention, and reconciliation to dated exchange masters remain
  unverified here.
- **NSE:** final daily reports establish separate archive context only. Even the
  [historical order and trade product](https://www.nseindia.com/market-data/eod-historical-data-subscription)
  cannot recover original client receipt times from exchange timestamps. Modeled and exchange-only
  clocks are explicitly flagged, not converted into prospective observations.

A future authorized capture needs independently verified purpose, retention and sharing terms,
an actual user-authorized data-only read, source sequence/gap and clock evidence, independent
dated calendar/master agreement, and repeatability across expiry cycles. No manifest digest,
locally healthy sample or payment tier substitutes for that proof. No such evidence was acquired
by this preflight.
