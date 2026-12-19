# NIFTY daily report mark quality

This local research tool consumes the normalized daily derivatives archive exported by
`data.nse_fo_daily`. It checks model consistency of one **report session**, isolated by expiry,
strike, option side and price basis. It does not open a provider connection or consume
intraday books, and does not feed Trade Hunt, candidate ranking, paper orders or live execution.
No market option mark result is published here.

## Run with local, authorized files

From `apps/engine`, first use the independent [daily archive normalizer](../apps/engine/data/nse_fo_daily.py)
for a synthetic QA fixture or a private archive explicitly admitted for retrospective research.
Keep all such outputs on an approved local drive. Hold the original exchange file and actual
receipt clock separately. A digest proves byte identity, not the authenticity of a timestamp,
synchronization, or legal rights.

```bash
python -m monument.eod_mark_quality normalized-daily.json quality-request.json > quality-result.json
python -m monument.eod_mark_quality normalized-daily.json quality-request.json > recomputed.json
```

Those two commands are for the exact built-in synthetic fixture only. For a private archive, the
independent source replay is mandatory. Supply the original local file, receipt, current approved
written scope, separately confirmed rights ID, explicit verification time, and a new private local
output file:

```bash
python -m monument.eod_mark_quality normalized-daily.json quality-request.json \
  --source-file ORIGINAL.zip --receipt RECEIPT.json --rights RIGHTS.json \
  --approved-rights-id INDEPENDENTLY_REVIEWED_ID \
  --verification-as-of CURRENT_UTC_TIMESTAMP --private-result PRIVATE_RESULT.json
```

Private stdout contains only status and study ID, with no mark rows; an existing result file
cannot be overwritten. The original rights scope must still be active for retrospective research.

Compare the canonical outputs under the same Python/runtime and sources; they contain a content ID,
local normalized-export digest (only when visible at the cutoff), pricing and calculation hashes,
known valuation assumptions, and every included or excluded option mark. The reports can contain
private contract marks and are not publication artifacts. Don’t check the input or result into git.
The CLI exits 2 on malformed, mismatched, or unapproved inputs. If the archive has not arrived by
the cutoff, it returns `archive_not_known` and does not display actual receipt time, terms or rows.

The following is a **fictional** request shape. Substitute the exact session/archive digest and
independently retained valuation memo(s); the placeholder digests do not constitute authority:

```json
{
  "protocol": "nifty-eod-mark-quality-request-v1",
  "session": "2026-07-29",
  "cutoff": "2026-07-29T12:00:00Z",
  "source_archive": "9999999999999999999999999999999999999999999999999999999999999999",
  "basis": "close",
  "per_mark_tolerance_paise": 1,
  "terms": [{
    "expiry": "2027-01-28",
    "valuation_at": "2026-07-29T10:00:00Z",
    "expires_at": "2027-01-28T10:00:00Z",
    "known_at": "2026-07-29T09:59:59Z",
    "rate": 0.04,
    "dividend": 0.01,
    "assumption": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }]
}
```

Rate and dividend are static annual decimals for that assumed valuation/expiry. Valuation and
expiry datetimes must fall on their declared Indian session dates. The memo may follow a defined
modeling convention, but cannot represent same-clock observations unless independently verified.
Model IV and Greek computation requires the archive to have arrived, terms known at or before
the valuation convention, an unexpired later-session expiry, and one consistent reported
underlying for that expiry. A late term already visible by research cutoff is insufficient for
that earlier valuation; an unknown term beyond cutoff cannot affect the result. Empty terms
produce counts and pairing diagnostics only. The tool does not infer rate, dividends, carry,
model yield, or expiry time from the same option prices being screened.

## Interpret the result

- **Close:** only the report's close field, excluded when the report has zero volume, is missing,
  or is nonpositive. Nonzero volume does not establish an individual close timestamp or spread.
- **Settlement:** only the report's settlement field; no substitution from close and no claim
  about final exercise or physically realizable settlement. Zero-volume settlement marks remain
  identifiable by volume and can be screened as reported values.
- Same-expiry CE–PE pairs require the exact strike in paise on both legs; no deduced strike, lot
  normalization, expired contract, or substitute mark. The expected parity difference in premium
  points is the reported spot discounted at the assumed dividend rate minus strike discounted at
  the assumed funding rate. Also show the parity-implied forward. Each strike with a missing
  counterpart or mark retains an explicit reason.
- Screen individual European static bounds and same-side vertical/convexity constraints at
  the actual irregular strikes. The configured per-leg tolerance is a quality allowance, not a
  spread or executable arbitrage bound. Pair, vertical and convexity comparisons allow twice
  that one-leg amount; the report preserves exact marks and signed residuals, even when flagged.
- The existing European pricing kernel supplies IV and Greeks on safely invertible positive
  marks with explicit status when bounds, vega, or the solver disallow inversion. No snapping
  of invalid values, carry fitting, smile interpolation, smoothing, or options forecasting.

There is no observation of synchronized quotes, an opening or closing book, a fill, hedgeable
transaction costs, or a price-discovery opportunity. A discrepancy is not an arbitrage claim.
A non-flagged report is not evidence of execution readiness.

## Verify

```bash
python -m pytest tests/test_eod_mark_quality.py
```

The hand fixtures independently price three irregular strikes for a fictional European model,
check discounting, near-25% inversion and put-call delta parity, exercise mixed availability and
settlement without substituting marks, and retain deliberately injected bounds, vertical and
convexity failures. Tests also cover exact cutoff admission, no future terms, mismatched scope,
zero-day expiry, research-use permission and a fresh subprocess against the actual normalized
synthetic export. An output with no market observations cannot establish live or historical
model accuracy.
