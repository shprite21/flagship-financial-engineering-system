# NIFTY Bhavcopy daily mark comparator

This is an offline check of how a fixed rule behaves on **reported daily marks**. It cannot validate Monument’s intraday model, realized or executable returns, a fill price, liquidity, prospective out-of-sample performance, expected edge, or permission to trade. All outputs remain `NO SIGNAL`. No provider API, credentials, broker, network access, strategy activation, or automated file discovery outside the supplied calendar and directory is used.

## Inputs and reconstruction

Use a separate local work folder **outside the repository checkout** for private inputs and results. Never commit Bhavcopy archives, receipts, a rights record, or an exported private proof. A calendar uses the same JSON envelope [described for the planner](README.md): `venue=XNSE`, an externally verified calendar source SHA-256, a declared registration timestamp and chronological dated session-open/close pairs. Use `synthetic-fixture` for fictional dates and prices, `operator-declared-calendar` otherwise. The parser takes the explicit calendar as a declaration; it does not infer holidays or independently establish calendar authenticity or prospective registration. Use no more than 128 sessions or 250,000 total admitted rows in one execution.

Name each input pair by session inside the local report directory: `YYYY-MM-DD.receipt.json` and `YYYY-MM-DD.zip` or `YYYY-MM-DD.csv`. Use original NSE derivatives final UDiFF report bytes. The receipt follows `data.nse_fo_daily.Receipt` and binds the exact archive SHA-256, byte count, format, session, acquisition timestamp and classification. Private sources require a local, operator-reviewed rights file and its matching typed `RightsRecord.id()` pin, including the explicit `retrospective-backtest` purpose; that declaration is not legal or exchange attestation. The comparator reopens the original bytes through the daily admission parser. It cannot establish a missing or false acquisition timestamp. An archive downloaded today is not a client receipt at its historical session. A separately registered retrospective test based on publication availability would need independent dates for actual publication, or an explicitly modeled and preregistered lag; neither can substitute for this comparator’s observed receipt clock. A visible report needs a receipt after its explicit scheduled close and at or before the separately supplied audit cutoff. Reports not yet received at that cutoff and explicitly missing dates stay missing; received reports that do not match their receipt stop the run.

From the repository root, using the locked engine Python:

```text
python -B research/validation/nifty-empirical/daily_baseline.py local-calendar.json local-archives --audit-cutoff 2026-12-12T13:00:00Z
```

Use a suitable future audit cutoff for your files instead of the example. For a privately authorized archive supply `--rights local-rights.json --approved-rights-id <reviewed-record-sha256> --private-output local-proof.json`. The private proof is not printed. To reproduce an existing output, use `--verify local-proof.json` instead of `--private-output`. Verification reparses the original reports and compares the full proof, independent of a single LF/CRLF line terminator. A local run on a private archive does not authorize redistribution of its report output.

## Fixed rule and limitations

- Starting at the third scheduled date and stepping two dates at a time, freeze the direction and contract choices at that date’s **open**, using only the preceding two scheduled final reports received by then. Missing/late history blocks the comparison; it is never replaced with older data or a future receipt. Rising reported underlying selects the call, falling selects the put, equal marks abstain.
- Pick the earliest paired actual expiry **strictly after** the planned exit date, then nearest strike to the previous report’s underlying, ties lower. Same-call and same-put controls use that exact pair, and the cash control always abstains. Lot/expiry/strike/side must remain the exact same terms across selection and both marks; dated token identity is not rolled or substituted.
- Value on the frozen origin date’s **later** official close and next scheduled date’s close; no mark used to choose the trade can price the entry, and the funded intervals do not overlap. A mark is used only with positive reported volume and positive price on both dates. Those checks say nothing about volume at the close, one-lot availability, executable sides, opening auctions, expiry cash settlement, or exit proceeds.
- One lot, no funding/account/reinvestment inference. Illustrative cost is 10 bps of each mark’s notional and 30 bps stress, neither a dated NSE or broker fee schedule. Totals are report mark change less assumed cost; the audit does not use report `LastPric` or `SttlmPric`. Cash is exactly zero; an unknowable mark is never a zero. A missing, zero-volume or changed contract mark can withhold the whole-calendar comparison. Common-available results are only a descriptive, potentially selectively retained subset. No confidence interval or annualized return is shown.

Tests fabricate their own tiny reports with known arithmetic, token changes, exact receipt-boundary, missing/zero-volume and future-perturbation cases. They exercise the real CLI and source-pinned output replay:

```text
cd apps/engine
python -B -m pytest -p no:cacheprovider tests/test_nifty_daily_baseline.py
```

The separate intraday study still needs rights, a verified native book/receipt clock with sizes, empirical origin windows, dated fees, reserved outcomes and forward shadow evidence. A positive daily number clears none of those gates.
