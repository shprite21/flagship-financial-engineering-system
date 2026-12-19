# Managed synthetic one-lot position rehearsal

This is the K4/L research slice of the master specification. It uses Monument's existing verified synthetic tape, issue and one-lot cash registration. It provides an additional offline replay artifact in the same immutable evidence store, not alternative bid/ask data, account activation, broker orders, or a claim that an exchange will fill a trade.

## Run on a local synthetic capture

Export a **Decision replay** issue and the corresponding **Replay charts** synthetic tape. Freeze a one-lot registration with `monument.paper_rehearsal register` as in the [existing walkthrough](README.md). Save a policy JSON before running its outcome. This illustrative mechanical configuration uses price **ticks**, not INR or percentage:

```json
{
  "hard_stop_ticks": 25,
  "target_ticks": 50,
  "trail_activation_ticks": 20,
  "trail_distance_ticks": 10,
  "breakeven_activation_ticks": 25,
  "max_hold_seconds": 90,
  "bid_outage_start_second": 70,
  "bid_outage_seconds": 60
}
```

The outage is a deliberately modeled missing bid after the original entry deadline. Remove both outage fields for the normal synthetic tape. Optional `risk_exit_second`, `squareoff_second` and `invalidation_second` schedule offline gates at fixed seconds after issue. They are not an exchange calendar, risk forecast or broker command. Max hold is measured from the **entry receipt**. From `apps/engine`:

```bash
python -B -m monument.position_rehearsal plan reg.json issue.json policy.json > managed-plan.json
python -B -m monument.position_rehearsal run managed-plan.json tape.json --through-seconds 180 --archive-root ./position-evidence > managed-result.json
python -B -m monument.position_rehearsal verify managed-result.json tape.json
```

Use a shorter virtual cutoff for the in-flight view. Replay verifies the complete canonical artifact against its original synthetic tape and frozen policy. Re-running with the same cutoff in the local evidence store returns the same artifact ID rather than creating another economic trade. The prior fault-drill SQLite journal and its export format are unchanged.

## Causal conventions

- The published one-lot account still controls entry ask, whole lot, limit, initial risk, cash and fees. Held exposure is never hidden when no exit quote qualifies. A predeclared mandatory clock at or before acquisition prohibits entry. Cash and the fill chain reconcile via the existing durable journal verifier; no separate capital pool, margin model, or pricing provider is used.
- Interpret the quote stream in receipt order, breaking ties by known source sequence. Process timed actions when their virtual time is reached. At an indistinguishable quote clock, apply risk, square-off, pre-existing protective stop, timeout, invalidation, then target. Freeze the chosen intent. Additional timed requests never create a second exit.
- Trigger levels and fills are distinct. A protective stop checks the **previously effective** level. A valid bid may tighten a fixed-distance trail only for later observations. Breakeven first covers both fees in rounded-up ticks. Neither guarantees a fill at that level: the exit waits for the first sound bid whose economic event is at least 250 ms after the request. A delayed old receipt does not qualify. Prices may gap through a stop. A missing, stale or undersized book never closes the position.
- Every attempted quote includes economic and receipt clocks, source sequence, eligibility reasons and the stop in force before processing. The artifact separately records stop changes, requested exit, terminal tag, fill events, cash, fee reserve and net P&L. Signed MFE/MAE here mean max/min observed executable-side hypothetical net P&L after charges; a negative max means no positive priced observation. Current unrealized P&L is withheld when the most recent book failed or its economic mark is stale. An unfilled position has no realized P&L.

Only a single long CE/PE lot, one full target, fixed-distance trail, fee-aware breakeven and predefined simulated time/invalidations are implemented. No partial exits, runners, ATR, options margin, historical/live entitlement, external receipts, UI markers, or workflow for real orders is implied by this synthetic check.

## Verification

```bash
python -B -m pytest -q tests/test_monument_position_rehearsal.py tests/test_monument_paper_rehearsal.py tests/test_monument_paper_rehearsal_journal.py
```

Tests check trigger/eligibility/fill separation, gap loss, future and delayed-receipt invariants, deterministic conflicts, held risk under missing bids, integer paise, exact offline export replay, and immutable store output in a separate CLI process.
