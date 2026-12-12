# Historical macro observations and vintages

The **Inspect macroeconomic vintages** action in the advanced evidence workbench answers what a selected provider archive could show at a given decision timestamp. Its observations can be exported alongside the evidence that produced them. All values retain the underlying series' units. For example, the default World Bank WDI indicator reports India's annual consumer price inflation in percent.

## Capture an indicator

Choose `world_bank`, country `IND` and series `FP.CPI.TOTL.ZG`. The default period is 2015 through 2024. Run with an empty decision timestamp and snapshot ID. The service retrieves the World Bank WDI response and records when the last page finished. Yearly observations use December 31 as the reference-period label. The capture date is the earliest demonstrated availability of that version. World Bank's database update date does not establish the historical publication time for each value. [World Bank Indicators API](https://datahelpdesk.worldbank.org/knowledgebase/articles/898581-api-basic-call-structures)

For US series, choose `fred` and supply a series ID such as `CPIAUCSL`. Set `FRED_API_KEY` in the gateway/engine process environment before launching the service. The key is sent to the official FRED endpoint and omitted from result configuration, archives and job errors. Data owners' publication rights remain series specific. The provider's observations endpoint returns inclusive real-time validity intervals when queried over the full vintage range. [FRED observations API](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) · [FRED real-time periods](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html)

The service accepts one source per request and freezes all returned UTF-8 JSON pages with SHA-256 hashes. It verifies pagination counts and rejects overlapping vintages, nonfinite values, unexpected World Bank identifiers and partial responses. Limits are 12,000 records and two megabytes. A 429 response permits one bounded retry with a short numeric retry interval. Longer or repeated limits end the action with a retry message. Provider substitutions change source identity and require a new request.

## Query a prior information set

To carry an archive through to a dated whole-share allocation, select **Backtest macro-conditioned exposure** and set both decision dates. The [worked release and revision study](macro-regime-validation.md) includes the fixed-window protocol, fallback counts, independent cash reconciliation and an offline exercise.

Enter a saved macro result ID in `snapshot_id`, keep the original provider, series, country and observation window and set `decision_utc` to an offset-bearing timestamp. Each successful query produces its own immutable result. The decision must precede or equal capture completion.

For FRED, let *D* be the last completed civil date in America/Chicago at the decision instant. A row belongs in the as-of table if its period label is at or before *D* and its inclusive vintage interval contains *D*. This deliberately delays admission until after the vintage day has ended. Intraday release times would require a separately verified release calendar. The table supplies the visible vintage's start and value. Its future revision date stays in the raw archive. Missing observations appear as null. Periods with no eligible vintage are absent.

For World Bank, a decision earlier than completion returns zero eligible rows even if their period labels are years old. A decision at capture completion can show the available completed years. The archive supports current-vintage descriptive analysis. Historical revision effects require dated provider vintages or multiple contemporaneously captured archives.

Use the **Macro observations** table for historical feature values. The raw archive and archive counts describe the complete retrieval, including evidence from after a historical decision. For portfolio research, align each decision to the exchange session and its actual close before requesting an as-of view. Raw index values and annual percentages represent different economic quantities and require explicit transformations before comparison.

## Verification and replay

From `apps/engine`, run the following in the locked environment.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_qresearch_macro.py -q
.\.venv\Scripts\python.exe -m qresearch.replay 'C:\private\macro-result.json'
```

Replay reconstructs the table from the saved pages, verifies hashes and compares the complete result under the recorded code/dependency fingerprint. Tests use provider-shaped controlled responses to check the Central-time boundary in winter and summer, future revision perturbations, missing values, source identity, page corruption, bounded retries, offline reuse and persisted artifact replay.

The unkeyed World Bank query for the default request completed on November 26, 2026 at 13:03:23 UTC, returning ten annual records with ten eligible observations. The response page SHA-256 was `64bab8ecfebc2eb36ea84b7978793a169e445803d5d1c447a67bc45d2b4c8d2b`. A fresh query may retrieve revised data. FRED verification used controlled responses. A live FRED result requires a separately authorized API key.
