# NSE F&O final daily report: offline private import

Use this separate **end-of-day** path with a legitimately received local copy of the NSE
F&O UDiFF final report. It is not a downloader, provider account session, order interface,
or real-time source. It never prints quote rows or stores a raw copy. The CLI prints only
classification, session/receipt and row counts. The optional canonical normalized package
is a new **private** file and never replaces an existing file. Use a non-shared directory
outside the checkout; do not commit data, permissions records, reports, or normalized packages.
The tool cannot identify every operating-system network or sync mount.

From `apps/engine` in the locked environment:

```powershell
python -m data.nse_fo_daily $archive --receipt $receipt --rights $reviewedRights `
  --approved-rights-id $approvedId --as-of $cutoffUtc --private-export $localOutput
```

The [NSE site terms](https://betanseapi.nseindia.com/static/nse-terms-of-use) impose written
permission requirements and prohibit website-data use for virtual trading or simulation.
A public download link is **not** authorization to store, normalize, backtest or redistribute.
Use a separately permitted source under a written [NSE or authorized data agreement](https://betanseapi.nseindia.com/static/market-data/nse-data-policy).
Do not use this workflow for website data without scope-specific written authorization.
No permissions are bundled.

For a **private** input, supply a redacted local review summary of a written authorization,
an authorization ID independently pinned by its reviewer, and the exact archive receipt.
The summary binds the original written agreement digest, eligible dates, approval time, actual
use/retention deadlines, and explicit private local retention and normalization. Review the
written grant for the precise purpose. `retrospective-research` allows only its documented
offline analysis; `retrospective-backtest` must be explicitly covered separately before any
research execution simulation. Public sharing, live use and physical orders are never enabled.
The summary does not authenticate the agreement or substitute for reviewing it. The importer
checks its declared scope, receipt time, explicit reporting cutoff and current UTC clock
**before opening the private raw source**. An expired grant cannot be used by passing an earlier
cutoff. This slice deliberately does not check an individual user's eligibility under a written
agreement; that needs human review and separately retained evidence.

## Input and output semantics

- The input is a local UTF-8 UDiFF CSV or ZIP containing exactly the expected final report member
  for the supplied session. Archive length and SHA-256 must equal the receipt. A changed report
  must be recorded separately. F&O `FO`, `NSE` and `F1` with the reviewed header is the supported
  format. Unsupported sessions/schema do not fall back to guesses. Other underlyings are ignored.
- Opening/high/low/close, last price and reported settlement are different fields. Empty stays
  null; literal zero stays zero. INR prices normalize to exact integer paise, not rounded floats.
  Volume, open interest and trade counts remain in report units. No intraday receipt clock,
  spread, depth, executable quote, test fill, trade timestamp, full listed universe, expiry time,
  assumed weekly expiry rule or clearing/cash-settlement proof comes from a final report.
  A row with zero reported volume may have marks but no evidence of a trade that session.
- `contract_id` binds side, strike, reported and actual expiry dates, lot and contract kind.
  Equivalent terms across sessions are not proof of continuing listing. `instrument_version`
  additionally binds the exact session, token and source archive. Both duplicate tokens and
  ambiguous same-session terms fail closed. Do not join by raw token across days.
- Final report publication time is optional when actually observed and recorded, while the
  caller's local receipt time is mandatory; neither is a historical tick arrival. Do not expose
  any row before its verified local receipt. Contract-specific calendars, last trading instants,
  units of any auxiliary sources, and actual clearing settlements need separate dated evidence.

The [typed schema](../apps/engine/data/nse_fo_daily.py) defines the exact review, receipt and
package fields. `checked_export(raw)` checks canonical shape, local byte identity and internal
terms; for real source provenance, call `replay_export(raw, source, receipt, reviewedRights, ...)`
with the authorized inputs. Rehashing a normalized package cannot establish a written permission
or that the prices came from the original report. The fixture helper `fixture_files()` and
[tests](../apps/engine/tests/test_nse_fo_daily.py) are all invented, including branch fixtures for
rights and retention. The importer rejects relabelling arbitrary rows as its exact synthetic
fixture. No real archive, written grant, credentials, live quote, order, or exercise event was used
to verify this slice.
