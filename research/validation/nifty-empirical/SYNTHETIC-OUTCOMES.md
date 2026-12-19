# Reconcile synthetic scenarios on the frozen NIFTY plan

Use this sidecar only for explicitly synthetic scenario outcomes. It rebuilds the exact `plan.py` artifact from the original calendar and optional `--coverage` shards, compares the manifest bytes, and accepts only a cohort's common option-origin IDs. It never reads broker data, quote prices or real-market outcomes. Neither the plan nor this sidecar authenticates a fill.

    python -B research/validation/nifty-empirical/score.py calendar.json plan.json outcomes.json --coverage coverage-shard.json

Complete the synthetic outcomes JSON with classification `synthetic-fixture-outcomes`, `plan_id`, `synthetic_source_sha256`, `partition`, `horizon` and `rows`. Each row has `origin`, `arm`, `scenario`, `status`, `net_pnl_paise` (integer or null), and `recorded_at` (canonical UTC, no earlier than the deadline). Declare one row for each applicable origin, arm and scenario. The denominator is the exact common cohort and is never shortened:

- `no_trade`: always an explicit zero; the no-trade control accepts no other status.
- `nonfill`: known nonpositive cost, or explicit zero when costless. It cannot be recorded as a profit.
- `unpriced`: null only. It makes that arm and affected comparisons unavailable.
- `filled`: signed net paise from the external **synthetic** fixture's accounting. The term is a fixture status, not an assertion of executable market liquidity.

Output preserves counts for missing, nonfill and unpriced outcomes for base and stress arms. It reports complete net INR and candidate-minus-control INR per opportunity against no trade and the locked-ATM control, or null when any common origin is unavailable. No best-arm promotion, calibration, confidence claim or live action.

Verification from `apps/engine`: `python -B -m unittest discover -s tests -p test_nifty_empirical_score.py -v`.
