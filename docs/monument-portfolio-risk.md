# Shared-risk envelope for synthetic long NIFTY options

From `apps/engine`:

```bash
python -m monument.portfolio_risk --example > portfolio-risk.json
python -m monument.portfolio_risk --verify portfolio-risk.json
```

For an alternative synthetic configuration, copy `body.input` into a separate JSON
file and run `--input <file>`. The portfolio uses the existing multi-leg scenario
schema. It accepts long CE and PE whole lots only; define each contract once and
assign it to one named strategy sleeve. Set all limits before inspecting the result.
The bounded grid must cover upward/downward spot and IV changes within 24 hours and
no later than earliest expiry. There are no online service calls.

Cash consumption is sum of ask times whole contract units plus leg entry fees.
A second fee reserve for a simulated exit counts against shared cash, the debit
at-risk limit and each sleeve's cap. No internal or cross-contract cash offsets,
collateral credits or future profits are assumed. Net delta may offset while
gross absolute delta, portfolio gamma and vega must independently qualify.
Delta is per point of spot, gamma per point squared for P&L expansion, and
vega INR per one percentage point of annualized volatility. Full repricing
uses the shared European model; at first expiry the original calculator settles
the matured legs and theoretically marks survivors. Fees are subtracted from the
marked result. Within the chosen spot interval, a deterministic convex derivative search also
checks the inter-grid minimum for each supplied IV shock, including an expiry
kink. A coarse grid therefore cannot hide an interior loss trough. This is not
a worldwide price/volatility bound; the full-debit cap is separate.

The canonical artifact binds the input, source and underlying scenario artifact.
The fixture is not dated market evidence. Greeks and stress marks supply neither
probabilities nor broker-valued positions. All requests expose disabled execution,
including `PASS_FIXTURE_ONLY`. This is a preflight calculation, not an order,
broker margin calculation, account risk decision, or replacement for persisted
paper ledgers. There is no new API route or configuration change.
