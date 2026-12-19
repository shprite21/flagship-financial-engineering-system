# Read-only NIFTY capture continuity

The [quote bundle preflight](nifty-private-quote-admission.md) checks the normalized local row
sequence, not what the upstream recorder might have missed. This separate **metadata-only** offline
audit projects the recorded packet timeline through a UTC cutoff. It requires a pinned archive head.
An optional separately pinned expected sequence boundary, known by the cutoff, supplies the
denominator. Without that boundary, contiguous-looking packets still have **unknown** coverage.

From `apps/engine`:

```powershell
python -m data.nifty_capture_continuity "C:\private-research\capture-metadata" `
  --through-utc 2026-12-17T05:05:00Z --archive-head $pinnedHead `
  --boundary-id $pinnedBoundary
```

Set `$pinnedHead` and `$pinnedBoundary` to their independently retained IDs.

Files: `scope.json` names one channel and sequence epoch, the asserted numbering mode, and the
digests of normalized manifest and capture metadata. `receipts.ndjson` contains ordered
`connect`, `disconnect` and packet metadata entries; no payload or quote prices. Preserve metadata for every packet in the declared
counter domain, not just packets containing one instrument, or filtering can look like
transmission gaps. Each entry carries its ordinal and previous canonical entry ID (scope ID
for the first). A packet carries provider
sequence, exchange time, first-or-repeat local recording time, payload digest, and observed versus
repair delivery. The optional `boundary.json` contains one externally attested inclusive sequence
range and when its evidence first became known; pin its canonical ID separately. Do not use a
normalized digest or the recorder's metadata digest as the boundary evidence. See the
[typed format and IDs](../apps/engine/data/nifty_capture_continuity.py) and
[executable fixture](../apps/engine/tests/test_nifty_capture_continuity.py).

The verifier checks the entire local archive chain but computes and returns **only the cutoff
prefix**. Repair can cover a missing index in a later prefix; it cannot change the earlier
missing-range report, replace the first receipt, or substitute exchange time for arrival time.
Identical retransmission is idempotent; mismatched payload or exchange time for the same sequence
creates a persistent conflict. A sequence reset requires a distinct scope epoch with its own
boundary. Connection records do not prove process liveness. A covered range including first-seen
repairs, out-of-order messages, conflict or reconnect is not a continuous observation. The report
counts missing sequences and caps printed ranges at 128. Internally it never allocates storage
proportional to the size of the declared counter range.

Exit **0** is a clean caller-labelled synthetic prefix, **2** is invalid/rejected input,
and **3** is unknown, gapped, repaired, or otherwise blocked. The cutoff report binds the local
scope, separately pinned witness and hash-chain prefix only. It does not prove provider identity,
contract data correctness, packet authenticity or an independent rights grant. The described
contiguous-counter convention must first be verified for any actual authorized provider and
channel, including upstream resets, gaps, envelopes and snapshot sequence rules. FYERS remains
blocked before opening its archive. No external dataset is admitted, no provider connected,
and no F01–F25 step, execution permission or signal is promoted by these fixtures.
