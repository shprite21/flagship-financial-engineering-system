# Monument synthetic CE/PE scenario economics

This offline research command starts from a frozen Candidate Rank **issue**, not its later outcome review. It reconstructs the issue from the existing verified chart-tape and opposite-expiry chain exports before calculating anything. The original rank, signal **NO SIGNAL**, and disabled execution do not change. It reads no quotes from a provider and does not establish tradability or calibrate risk.

For each quoted candidate, compare four evaluation times (5, 15, 30 and 60 minutes) and a 3×3 deterministic grid: spot at −2, 0 or +2 EWMA log-return standard deviations from modeled mean, crossed with independent absolute IV changes of −1.5, 0 or +1.5 percentage points. A horizon marks the option at the hypothetical exit time, not at its expiry. Missing prices, unavailable forecasts and out-of-validity horizons produce explicit reasons instead of an entry or P&L.

The seeded synthetic distribution uses 256, 1,024 or 4,096 equally weighted standard-normal pairs. The spot component comes from the frozen trailing-close EWMA distribution. The annualized IV change is a separate assumption: by default its standard deviation is 1 percentage point at 15 minutes, scaled by square root of time, and its correlation with standardized spot is −0.35. It is not fitted from the fixture or estimated from exchange observations. Volatility is floored at 1%; diagnostics count clipped draws. Contracts and horizons share normalized draws for paired sensitivity, not a jointly simulated market path.

Buy one hypothetical lot at frozen ask plus one tick. Price the exit with the existing European model at its own remaining maturity, floor to tick, subtract frozen bid-side width and one adverse tick, then floor at zero. Deduct the existing synthetic flat fee once on each side. The exact signed cash quantity applies lot × multiplier once. Abstain remains zero incremental P&L and risk; no order or account can be created. No provider fee schedule, queue position, depth beyond the displayed size check, borrow, settlement or financing is verified.

Reported fields include mean net P&L, P&L dispersion, modeled positive and flat probabilities, worst observed P&L, the long entry-cost loss floor, and VaR/expected shortfall at 95% on **signed loss = −net P&L**. Empirical VaR is the left-inverse 95th percentile. ES is the average of the worst 5% probability mass, including fractional weight at the boundary. The grid is not a probability model. A result with every scenario profitable can have negative signed VaR or ES. None of these are market frequencies or measured trading results.

Run from `apps/engine` with its pinned environment and existing exact source exports:

```sh
python -m monument.scenario_risk build --rank frozen.json --tape tape.json --companion companion.json --output risk.json
python -m monument.scenario_risk verify --rank frozen.json --tape tape.json --companion companion.json --report risk.json
```

`--paths 256 --seed 41913 --iv-std 0.01 --rho -0.35` reproduces a smaller example; all settings and per-cell outcome digests are retained. Output files are exclusive, and verification recomputes the report byte for byte without inspecting a candidate outcome review. This does not add REST, browser, paper, calendar-spread, short or broker workflows.
