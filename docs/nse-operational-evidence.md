# First daily NSE paper deployment: offline evidence inventory

From `apps/engine` of a repository checkout in the locked engine environment:

```powershell
python -m paper.nse_operational_evidence
python -m paper.nse_operational_evidence --registry C:\private-research\candidate.json --through-utc 2026-12-20T10:00:00Z
```

The baseline verifies eight retained public result artifacts by byte digest and checks candidate,
study, replay and receipt-summary relationships. It supplies **all 25** operational rows and
shows **10** historical-alternative references (F03–F12) separately from **0** verified operational
steps. The earlier daily momentum candidate was rejected under the original mandate: net return
at threefold modeled costs was about −6.97%. The 70/135-session archive summaries and 19
ledger prefixes with seven modeled fills remain retrospective. They are not the same dataset
as the earlier candidate, authentic current observations, or prospective fills. The command reads
the summaries only; it does not obtain, reproduce, or attest the original private archive bytes.

The optional private registry is a completeness check, not a provider or reviewer. It carries
one cash-INR candidate with frozen strategy and dataset IDs plus one redacted receipt per gate.
Receipts declare the evidence class, local recording time, origin digest, immutable prerequisite
receipt IDs and bounded outcome. A source hash is a claim, not proof of a read. Scope mismatch,
reusing an origin as independent support for several gates, wrong ancestry and early
dependencies fail closed. Future receipts do not appear in an earlier report. Synthetic or
rehearsal entries cannot stand in for historical research or prospective work. For F19,
a conditional no-order receipt is distinct from an observed modeled order and requires a separate
triggered-fixture digest. It never counts as fill evidence. There is no writable registry service,
no API route, and no way to grant permissions from this checker.

An exit of 0 means the **audit ran**, not that deployment is ready. Exit 2 means invalid or
unavailable local inputs. The JSON never issues a signal or grants activation. Use the
[typed registry](../apps/engine/paper/nse_operational_evidence.py) and
[fixtures](../apps/engine/tests/test_nse_operational_evidence.py) for the exact input contract.
Do not put credential material, raw provider prices or private archives in a report or package.
FYERS restrictions remain intact. A different US or broker-paper record cannot close this
daily NSE reference. Actual closure still requires permitted account-specific source and rights
proof, a freshly preregistered qualifying candidate, and a distinct prospective paper period
verifying receipts, decisions, accounting, recovery and evidence export under that exact mandate.
