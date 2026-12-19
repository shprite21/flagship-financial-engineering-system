# Monument synthetic candidate ranking

This offline entry point extends the single-pair Decision Replay with at most 12 stand-alone long-option alternatives: three nearest listed strikes per expiry, CE and PE, across the weekly and monthly synthetic fixtures. It does not place orders or infer market edges. The actual signal remains **NO SIGNAL**, and execution is disabled.

Use a **Linked chart replay → Export full simulation** file, and **Export snapshot** for the opposite-expiry chain at the same fictional cutoff/scenario (for example, both fresh). The tape embeds its own chain. The runner verifies both snapshots and the tape, rejects mixed clocks, spot, futures, scenario or source, and uses the same observed spot prefix across all strikes/expiries. No candles are interpreted as order-book receipts.

From `apps/engine` using its pinned Python environment:

```sh
python -m monument.candidate_rank freeze --tape tape.json --companion companion.json --minute 30 --output frozen.json
python -m monument.candidate_rank reveal --tape tape.json --companion companion.json --package frozen.json --output reviewed.json
python -m monument.candidate_rank verify --tape tape.json --companion companion.json --package reviewed.json
```

- The strike grid is centered on the last closed spot; an unavailable close uses the initial spot solely to enumerate the grid, not to qualify a trade. Both expiries must be present to run the cross-expiry comparison. At most minutes 1–44 leave room for a complete 15-minute review inside the 60-minute tape.
- The candidate model is the existing Decision Replay, with its fixed six spot/volatility stresses, anchored strike-specific implied volatility and width, conservative quote-side costs and book checks. A delayed synthetic receipt applies to its CE/PE lane across the common grid. Receipts in each reviewed pair use pair-local sequences, not a cross-venue sequence. The model does not represent genuine quote correlation, option flow or outcome probabilities.
- The quote must pass the existing issue checks. Illustrative rank also requires positive mean stressed P&L and worst stressed P&L no worse than negative 25% of the initial ask premium. Sort by descending mean, then worst stressed P&L, each divided by initial quoted ask notional plus the existing two-sided flat fees and two ticks of stress. Break exact normalized-score ties by earlier expiry, lower strike, then contract ID. No passing row means abstain. Ranking alternatives is not simultaneous portfolio selection or a cash/margin approval.
- The frozen JSON retains all candidate rows, rejections and one chosen illustrative contract or null, without future samples or a full-tape digest. A separate review re-creates the issue before revealing later synthetic quotes for each pair. It never re-ranks on outcomes. Use `verify` to re-create either export from the canonical inputs and matching engine code. Both commands use exclusive output files.
- No browser/desktop or live service changes. Multi-leg baskets, calendar/ratio lifecycle, margin, actual quotes, calibrated probabilities, and production deployment are outside this change.
