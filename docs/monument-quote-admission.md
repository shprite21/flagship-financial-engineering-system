# Monument offline quote admission

From `apps/engine` in the locked engine environment:

```sh
python -m monument.quote_admission sources
python -m monument.quote_admission fixture --cycle weekly --scenario stale
python -m monument.quote_admission snapshot exported-snapshot.json
```

The source inventory reports documented capability, not a data license or connection. The audit only
reads the existing snapshot format and independently requires equality with the installed built-in
fixture after the canonical digest and numerical replay checks. Rehashing a modified or relabelled
snapshot cannot make it admissible. No store, API, login, credentials, or network transport is used.
Reports always leave real-market admission blocked, signal at `NO SIGNAL`, and execution disabled.

The audit distinguishes valid fixture identity from quote eligibility. It preserves the existing
point-in-time instrument contract and book checks, requires a full lot displayed on each side in the
fixture's units, and reports three integer microsecond quantities per receipt: event age from cutoff,
receipt age from cutoff, and receipt delay from event to receipt. It uses the existing three-second
event age and a 500 ms fixture-only maximum event skew versus spot/futures/VIX. A complete set is
admissible only for the synthetic quote study; valid stale, incomplete, and crossed fixtures remain
available for fault tests. Reported sizes do not imply any real fill, queue position, or execution.

## What is missing outside the synthetic fixture

- [FYERS API terms §§11–12](https://fyers.in/terms-and-conditions-api) restrict the proposed technical
  tool and paper uses. No alternate permission is recorded; the pre-existing deny stays in force.
- [Upstox's current chain schema](https://upstox.com/developer/api-documentation/get-pc-option-chain/)
  documents two sides and sizes. [Its expired candles](https://upstox.com/developer/api-documentation/get-expired-historical-candle-data/)
  contain OHLCV and OI, not a history of bid/ask books. [The usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/)
  describes private local use; it does not authorize putting raw data in this repo or sharing it with
  third parties. Account/plan, coverage, exact exchange-clock semantics and sequence fidelity are
  unverified.
- The existing NSE final-report receipt ledger is useful for retrospective coverage, not intraday
  quotes. [NSE offers historical order and trade data separately](https://www.nseindia.com/market-data/eod-historical-data-subscription);
  a permitted sample, complete sequence, and independent book reconstruction checks are still needed.
  Exchange event time cannot recover the original client's receipt time. Any modeled latency must
  remain explicitly labeled.

Before a real source can enter a separate private research flow, require documented rights for the
intended purpose, retention and access, a redacted authorized read, an independent dated contract
master, reconciled price/quantity units, and measured event/receipt timing, gaps and continuity
across relevant sessions. Even passing that data check is not proof of a tradable signal.
