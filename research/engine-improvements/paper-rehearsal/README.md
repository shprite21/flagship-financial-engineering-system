# Monument one-lot failure rehearsal

This is **offline synthetic option evidence only**: no paper account activation, placement, broker, real quote, or live execution. Use the existing Monument **Decision replay** issue and review exports. The two original `register` and `run` commands still work as before. The separate failure protocol does not alter the underlying decision, review, or synthetic tape.

## Run a failure drill

In Monument, export the frozen issue before revealing any outcome. Use a synthetic CE or PE with a visible, unblocked ask. From `apps/engine`, register the one-lot budget, choosing a decimal on-tick limit at least the issue's ask and no more than 400 ticks above it. Cash and risk are in **paise**; the quote limit is per unit in **rupees**. This is a simulation input, not a recommendation for order size or price.

```bash
python -B -m monument.paper_rehearsal register issue.json --side CE --cash-paise 10000000 --risk-paise 10000000 --limit-inr YOUR_LIMIT > registration.json
python -B -m monument.paper_rehearsal plan-drill registration.json issue.json --scenario exit_quote_stale > drill.json
python -B -m monument.paper_rehearsal advance-drill drill.json --stage issue > pending.json
```

After exporting the matching Monument **review**, advance to the first fixed window close and then the second. Each CLI invocation can be a separate process.

```bash
python -B -m monument.paper_rehearsal advance-drill drill.json --stage entry --review review.json --resume pending.json > after-entry.json
python -B -m monument.paper_rehearsal advance-drill drill.json --stage exit --review review.json --resume after-entry.json > after-exit.json
```

Re-run the last command or omit `--resume` to reproduce identical final bytes. Resume is version- and prefix-checked and rejects altered, later than requested, or incompatible checkpoints. Keep the original canonical plan and the synthetic review to resume. This is deterministic reconstruction with user-saved JSON receipts, not a stateful order server or crash recovery from a live broker. Registration and fault plans establish reproducible identities, not external timestamps.

| Predeclared fixture | After entry window | After exit window |
| --- | --- | --- |
| `baseline` | Exit pending if a one-lot ask is eligible | Close at first fresh eligible bid |
| `entry_quote_lost` | Entry expires; full reservation released | Still unfilled; never joins a later market |
| `exit_bid_lost` | Valid entry carried as one lot | Open and unpriced; no realized P&L |
| `exit_quote_stale` | Valid entry carried as one lot | The exit packet is delayed four seconds; stale arrivals are rejected and packets reaching the deadline too late are discarded |
| `exit_bid_recovers` | Valid entry carried as one lot | Model the first twenty seconds after exit opens without a bid, then use the first valid later receipt within the same window |

Outages apply to the registered side only. The receipt ledger names the affected window, displays original and simulated times separately, and retains why a quoted price was ineligible. The entry checkpoint consumes only receipts whose original time is at or before the entry close, excludes the exit window and has its own prefix digest. A verified review containing a later loss of a bid cannot change that prefix. Entry pays the ask and option close receives the bid; each side charges the original synthetic flat fee. The budget gate reserves limit × lot × multiplier rounded conservatively plus both fees. After entry it retains the closing fee reserve; reported gross capital at risk includes sunk premium and both fees while unpriced. The realized field remains unavailable until trading either closes or expires without any entry. Nothing prices an unobserved exit or assumes this model's first qualifying quote could be filled in a real market.

In a fresh weekly CE fixture at minute 30 (strike 25,000; 50 units; limit ₹192.10), the baseline filled sequences 242 and 362 for −₹150 net. The outage at entry booked nothing. Both failed exits left sequence 242 as the only fill, ₹9,060 gross capital at risk including fees, and no realized P&L. Recovery instead filled sequence 364, with −₹40 net. The more favorable realized outcome of that later synthetic quote does not establish the value of waiting.

Unlike the existing cash-equity paper service, this does not use the timed publisher, order queue, settlement tracker or SQLite account. Cash-equity's restart and paper-account tests do not establish options-order readiness.

## Verify

```bash
python -B -m pytest -q tests/test_monument_paper_rehearsal.py tests/test_monument_decisions.py tests/test_paper_trading.py
```

The CLI regression uses separate interpreter processes and checks identical resumed/direct results, not merely equality within a reused process.
