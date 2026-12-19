# Durable offline options rehearsal journal

The [fault rehearsal](README.md) models one synthetic lot and supports a manually saved JSON checkpoint. The optional durable journal runs that same model without asking the operator to save and supply each intermediate checkpoint. It is local-only, adds no account activation or API route, and cannot execute or route orders. It does not touch the existing cash-equity paper database.

## Run it

Create a synthetic `drill.json` as in the [original walkthrough](README.md). Choose a new local database file and a non-sensitive intent key. Run these from `apps/engine`, using the existing engine environment.

```bash
python -B -m monument.paper_rehearsal_journal register --db rehearsal.db --intent ce-outage drill.json
python -B -m monument.paper_rehearsal_journal status --db rehearsal.db --intent ce-outage
python -B -m monument.paper_rehearsal_journal advance --db rehearsal.db --intent ce-outage --stage entry review.json
# The process may exit or restart here.
python -B -m monument.paper_rehearsal_journal advance --db rehearsal.db --intent ce-outage --stage exit review.json
python -B -m monument.paper_rehearsal_journal export --db rehearsal.db --intent ce-outage > journal.json
python -B -m monument.paper_rehearsal_journal verify journal.json
```

The verified head records the phase, pending or unpriced state, one-lot simulated fills, cumulative cash, fee reservation, amount at risk, and whether realized P&L is available. New stages are committed only in order, after replay and cash/position reconciliation. Retries with the identical plan or consumed source return the original committed checkpoint; they add neither a database step nor a duplicate fill. A retry of an earlier committed phase returns that phase's checkpoint but does not move the journal's head backward. Check the head with `status`.

Only one intent is allowed for a given exact issue, side and fault scenario in each database, even if another key changes the simulated budget. Use a separate file for a different experiment with alternate budget assumptions; each database and run remain synthetic, not aggregated holdings. Choosing two fault scenarios creates two independent studies, not two fills against the same cash account.

## Failure semantics

- A dedicated SQLite file stores the frozen plan and append-only committed stages. A write transaction acquires the SQLite writer reservation before checking prior state; SQLite commits the phase and evidence together. A killed process can lose its uncommitted update, but replay from the previous committed phase does not duplicate fills. If the local SQLite file was interrupted, retry the intended write on the same file, or verify/export after reopening; do not delete journal sidecars manually. Use a local filesystem with normal SQLite durability guarantees.
- The entry phase persists only quotes whose source receipt falls at or before the first cutoff, even if the supplied synthetic review contains exit results. If the exit input rewrites that prefix, advancement fails. Different later evidence is allowed until the exit stage has been committed. Stale or absent bid means no simulated exit and no realized P&L, not a zero-price disposal.
- An exported JSON package contains the immutable plan, canonical phase evidence, content identities and verification chain. The verifier reuses the original rehearsal and recomputes integer paise, net lots, chronology, fee/cap reservation and hash-linked fills separately. It does not execute embedded code or fetch prices. The database format and the rehearsal calculation source must match. Verification proves consistency, not authorship, provider entitlement, authenticated fill, or external registration time.
- This is whole-stage simulated processing, with one leg and one lot. It does not implement queued market orders, partial options fills, clearing, order acknowledgments, live connectivity, or reconciliation to an external broker.

## Verify tests

```bash
python -B -m pytest -q tests/test_monument_paper_rehearsal_journal.py tests/test_monument_paper_rehearsal.py tests/test_monument_decisions.py
```

Tests cover separate-process restart, a forced process exit after SQL insert but before commit, two concurrent advances, alias and budget deduplication, rejection of an unrelated SQLite file, exact replay, and corrupted receipts/checkpoints.
