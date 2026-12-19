# Upstox V3: audit decoded local frames without trading

This CLI works from a private local decoded-frame recording or fictional test
fixture. It does not connect to a provider, obtain or read credentials, decode
Protobuf, normalize execution-grade books, record quotes itself, open an
account, or expose an API. The separate Upstox REST reader is for a private
point-in-time chain snapshot, not the stream.

Follow the [official V3 wire and field documentation](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/)
and the [private-use policy](https://upstox.com/developer/api-documentation/api-usage-policy/).
For an approved local data-only recorder, store private NDJSON, one object
per decoded frame in observed receive order. Supply exactly:

- `epoch`: positive local connection index, beginning at one and contiguous.
- `seq`: local receive counter assigned by the recorder, beginning at one
  for each connection. It is not an upstream source sequence.
- `received_ms`: actual local UTC epoch milliseconds when bytes arrived; do
  not populate it from the provider tick.
- `message`: the decoded V3 message. This audit checks `market_info` and
  its NSE F&O segment, then a complete first selected Full-depth snapshot on
  each connection. A fragmented or incomplete first frame is flagged rather
  than silently called a fully observed book.

From `apps/engine`, supply one or more selected provider contract keys established
by the separately reviewed dated instrument master:

```powershell
python -m data.upstox_feed_clock_audit $privateFile --scope private-upstox --instrument $firstKey --instrument $secondKey
```

Use `synthetic-fixture` for test files. The output is a data-minimized set of
counts, stable reasons and a local digest, not quote values, tokens, instrument
names, positions or raw packets. Exit 0 is structurally consistent only, exit
3 has unresolved clock/snapshot/quote diagnostics, and exit 2 rejects invalid
input. Do not send private data or its detailed receipts to the cloud or Git.

`currentTs` is a provider tick/envelope clock. `ltpc.ltt` is the last trade
time. Neither is a separately documented exchange event timestamp for the
best bid/ask. Receiver minus provider tick is not exchange-to-client delay
or quote age, and cannot establish how current either side was. Segment open
also does not prove a particular expiry is tradable. Real qualification still
needs a dated master/session, actual recorded receipts and trustworthy
upstream completeness/clock evidence. Every report keeps execution disabled;
even a spotless local audit is not permission to trade or data-quality proof
for the full historical study.
