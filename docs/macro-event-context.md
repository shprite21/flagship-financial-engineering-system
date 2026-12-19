# Six-pillar macro event context

The offline context adapter in [macro_context.py](../apps/engine/qresearch/macro_context.py) complements the existing [provider vintage workbook](macro-research.md). FRED's day-level vintages and World Bank's retrieval-time snapshot keep their existing conservative interpretation. Neither is converted into an exact intraday release clock or treated as a source of archived expectations.

The built-in fixture gives each pillar one clearly labelled fictional representative: monetary policy, inflation, yield curve, economic growth, FX and capital flows, and business cycle. Series metadata carries the unit, transformation, seasonal adjustment, and maximum reference-period age. No data services, credentials, vendor rights or actual RBI/Fed/INR data are used. This is **context only**, with **NO SIGNAL** and execution disabled. There is no weighted macro composite, probability of a trade, nor an assumption of an instantaneous market response.

## As-of semantics

- Calendar knowledge, scheduled release, reference-period end, actual publication and actual receipt are distinct. The latest due known event is shown even when it is missing or cancelled; an earlier observation cannot silently fill it. An upcoming calendar event is visible once its notice is known. A cancellation appears only when received.
- A published print is unavailable before its receipt, and revisions are separate from the first print. Publication age and receipt age are reported separately; staleness is based on reference-period age and cannot be reset by a revision. A stale surprise remains visible as historical context, not a fresh input.
- Raw surprise is **first print minus the last consensus known strictly before the scheduled release**. Post-release consensus and an expectation received at the scheduled timestamp are excluded. A first print without that expectation is shown with no surprise.
- The z-score uses the previous 4 to 12 eligible first-print surprises of the **same series and vintage convention**, using only prints known strictly before the subject's first publication. Their own pre-release expectations must exist. The sample standard deviation uses (n-1); insufficient or constant history produces no score. Later revisions and late prior receipts do not refit the published score.
- The fixture covers scheduled releases, delayed or absent receipts, revisions and cancellation. Unscheduled or early releases, series mapping changes, rescheduling, actual feed validation, historical strategy performance and live readiness are not established here. The exact-time schema forbids inventing an intraday timestamp for provider data with day precision.

## Reproduce

Run in the engine environment from `apps/engine`, using a new output filename:

```sh
python -B -m qresearch.macro_context --at 2026-12-17T08:20:00Z --out macro-context-example.json
python -B -m qresearch.macro_context --replay macro-context-example.json
python -B -m pytest -o addopts= -q tests/test_macro_context.py tests/test_qresearch_macro.py
```

The example cutoff yields:

| Fictional pillar | Status at 08:20 UTC |
|---|---|
| Monetary policy | Released; first print 2.5 minus expectation 2.0 gives +0.5 percentage points. Training examples [.1, .3, −.2, .4, .2, −.1] give z ≈ 1.6547. |
| Inflation | Awaiting receipt; released at 08:00, but first received at 08:45. |
| Yield curve | Released; no eligible pre-release consensus. |
| Economic growth | Cancelled; the cancellation was known at 08:05. |
| FX and capital flows | Awaiting release; receipt is missing from this fixture. |
| Business cycle | Stale; calendar and reference-period age are retained. |

The export contains only the context observable at its cutoff and the matching implementation fingerprint. It does not expose future fixture rows. Replay in a fresh process reconstructs and verifies the canonical bytes, and rejects an altered report even when its outer hash was recomputed. The recorded Linux run reproduced the example byte-for-byte and passed 20 tests (8 new context tests and 12 existing provider-vintage tests). The example JSON SHA-256 was e34306d99c5a60db96a003604329642da8b2b7d422285f1cf0e979b79d2448bb.
