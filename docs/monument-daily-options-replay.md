# Offline daily option contract replay

This is a limited **retrospective daily price reference model** for one long NIFTY option or one long same-expiry straddle/strangle. It is not a reconstructed intraday option chain, order book, depth or fill dataset. It does not enable an exchange, broker, or paper account. An unsuccessful setup remains unavailable; nothing silently falls back to synthetic or a different expiry.

## Data and clocks

1. Supply complete expected session dates with explicit UTC opens/closes and the source/knowledge time for that calendar. Include the date of the discontinued option's actual expiry if the replay reaches it. The code checks supplied chronology, not the independent authenticity or completeness of your calendar.
2. Specify the exact normalized economic contract IDs from an earlier listed daily report and an explicit UTC decision time and evidence digest. The earlier report must already have been received by that decision. An archive downloaded today cannot be treated as a receipt on the filename's earlier trading date. The importer checks receipt lineage, not evidence that the user had that file earlier; only provide independently substantiated clocks. The `OPEN` field is a session summary, not a transaction timestamp.
3. The first explicitly declared session open strictly **after** the decision is the entry reference, and only if every chosen option is actually listed with matching terms, nonzero reported volume and a positive opening price. The modeled prices become knowable no sooner than the completed source report receipt. Missing or unpriced days don't roll to a different execution date. Daily volume does not show how many lots were executable at the open.
4. If `exit_after_sessions` is set, the specified following session is the only modeled opening exit. Its open must also be strictly after entry evidence was received. A delayed receipt or missing/unpriced option cannot be repaired by backdating, selecting a later option or using a closing price as a fill. End-of-day close values are only marks: missing values remain gaps, and zero-volume marks are identified when supplied.
5. Official report settlement and underlying columns alone do not prove a final exercise payout. Unless a separately specified **synthetic** final index reference is known at its explicit expiry clock, the position remains unresolved at expiry. The synthetic calculator uses exact CE/PE intrinsic value and does not borrow the daily settlement column. The private path leaves actual expiry settlement unresolved pending an independent approved official fixing source.

All prices and financial values are integer paise. Quantity is the reported NIFTY lot size times the chosen whole lots, with premium multiplier ₹1 per point per underlying unit for this model. Long-only premium plus entry fees, plus the greater of exit or expiry fees, must fit starting cash and the explicit loss cap. The ending reserve is encumbrance, not another NAV charge. Two options form a synthetic package on the same report date, without a venue/atomic-fill claim. Cash movement, all whole units, market effective time, separate report receipt, actual dated instrument version and costs are in the evidence. The three fee fields are explicit model assumptions, not statutory charges.

## Synthetic CLI

Generate exact deterministic fixtures from [the F&O daily importer](nse-fo-private-import.md), for each test session, before naming their exact contract IDs. Run with the pinned Python environment from `apps/engine`:

```bash
python -B -m monument.daily_options_replay request.json --archive prior.json --archive entry.json --archive exit.json > result.json
python -B -m monument.daily_options_replay request.json --archive prior.json --archive entry.json --archive exit.json --verify result.json
```

Exported records are content-addressed and replay to identical canonical bytes using the same normalized archives and source version. For the reproducible request template and expected result, see the CLI test in `tests/test_monument_daily_options_replay.py`. That fixture uses constant fabricated ₹95/₹85 opens, 65 units per leg and ₹20 per side per leg; flat prices then yield **−₹80** from fees. These are hypothetical inputs and not market results.

## Private local use remains conditional

Only on a computer and in a directory your written grant actually covers, and only after independent human review, supply the separately reviewed `RightsRecord.id()` and one proof record per original archive, as shown below. The archive value is the exact original ZIP/CSV digest. Paths may be relative to the proof file. Never upload raw files, rights agreements or private-derived replay results to a remote agent or Git. This example assumes the local grant explicitly allows retrospective backtesting, private normalization, model use and retention; it is not a grant or account approval.

```json
[
  {"archive":"<actual original SHA-256>", "original":"original.zip", "receipt":"original.receipt.json", "rights":"reviewed-rights.json"}
]
```

```bash
python -B -m monument.daily_options_replay private-request.json --archive prior.json --archive entry.json --private-proof proofs.json --reviewed-rights-id <independently-reviewed-ID> --private-output private-result.json
```

Every private normalized package is reparsed from the original verified bytes and receipt under the exact reviewed pin and current written scope. A claim embedded in an otherwise valid export cannot authorize processing. The sanitized stdout contains only a result digest and status, not a table of private prices; the private file is written without overwriting a different result. Use the same proof options with `--verify private-result.json` instead of `--private-output` for local verification. No real private archive, rights or expiry payout was exercised for this implementation; the private-gate test uses a controlled report/rights verifier stub and verifies each reparse call.

Execute the tests with `python -B -m pytest -q tests/test_monument_daily_options_replay.py`.
