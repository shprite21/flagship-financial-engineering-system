# Dynamic replication and discrete hedge learning lab

Open **Learning lab → Study dynamic replication**. The lesson extends static European put–call parity into an exact two-state hedge and then a seeded numerical experiment for a discrete Black–Scholes delta hedge. It is a local teaching/research module for §P3 and §Q1 of the master specification, not an options signal, a market-data study or an executable order.

## Derive, experiment and check

1. The stock starts at 100 and ends at 80 or 120 after one year. Replicate a European call by solving $\Delta S_u + BR = V_u$ and $\Delta S_d + BR = V_d$, with the funding factor $R=e^{rT}$. The tree also checks its hedge price against the discounted expectation under the state weight $(S_0R-S_d)/(S_u-S_d)$. The branches are a separate stylized market, not a discretization calibrated to the GBM experiment.
2. Predict the effects of more frequent hedging. Run the matched-volatility, frictionless or volatility-mismatch preset, or enter European call/put terms. Compare hedge-error RMSE, cost at expiry, error percentiles, and the paired mean difference against one hedge. The plot and scrollable table use the same frozen output.
3. Try the numeric exercise before opening the hint or solution. The checker uses the separately solved tree, records the submitted share and cash numbers with timestamps and in-panel assistance, and does not infer authorship, outside help, learning progress or mastery.
4. Save an observation and reopen a previous run. The journal is versioned and browser-local; its predictions and notes do not modify the numerical artifact. Export the journal separately from the content-addressed research result. As with the prior lessons, opening a saved job requires its originating local engine store.

## Controlled experiment

The Python engine draws exact risk-neutral GBM increments on a shared 64-node grid using NumPy PCG64. A short option begins with the theoretical premium at the model volatility and finances a fractional-share delta hedge. Each comparison uses identical simulated paths, with 1, 4, 16 or 64 decisions before expiry. Cash earns the signed funding rate. Initial hedging, adjustments and final liquidation all incur the same proportional stock charge. The option is cash-settled after stock liquidation. Trading costs are carried through funding to expiry. No quote depth, option fees, dividends or market validation are assumed. The shared sample pairs the cadence comparisons; reported confidence intervals are Monte Carlo intervals for simulated means, not limits on actual losses.

Reference: call with spot/strike 100, tenor one year, annual funding 5%, hedge-model and realized volatility both 20%, 10 bp stock friction, 4,096 independent paths, seed 1729. Currency values are per underlying unit:

| Hedge decisions | RMSE before cost | RMSE after cost | Mean cost at expiry |
| ---: | ---: | ---: | ---: |
| 1 | 6.029555 | 6.036708 | 0.133670 |
| 4 | 3.210832 | 3.232109 | 0.183404 |
| 16 | 1.683385 | 1.718063 | 0.253494 |
| 64 | 0.850946 | 0.940972 | 0.381084 |

The model premium of 10.450584 is inside the simulation's discounted payoff interval **[9.958079, 10.867744]**. More frequent hedging reduced RMSE on these paths but raised the stock-hedge cost. The paired 64-minus-1 mean error interval was **[−0.237612, +0.130545]**, so the scenario does not establish a mean-P&L improvement. With 35% path volatility and the same 20% hedge model, the 64-node mean terminal error was **−6.337576** (Monte Carlo interval **[−6.437325, −6.237826]**). This is a model-mismatch demonstration, not a recommendation for any volatility forecast or hedge frequency.

The direct Python calculation took a median **38.6 ms** (10 warm repetitions, min 32.1 ms, max 62.2 ms) on a shared Linux cloud computer. This excludes Python process startup, queue, SQLite, gateway and browser rendering and is not a workstation or speedup claim.

## Reproduce

From `apps/engine` in the locked environment:

```bash
python -m pytest tests/test_dynamic_replication.py
python -m qresearch.replay PATH_TO_DOWNLOADED_JSON
```

The six focused tests cover independently solved calls and puts, a hand-written stock/cash/fee ledger, shared paths and cost controls, the deterministic zero-realized-volatility and negative-rate limit, input and cancellation checks, and fresh-process exact immutable replay.

From the repository root, using an installed Playwright runtime and Chromium or Edge:

```bash
Q_ENGINE_PYTHON=/path/to/python \
Q_PLAYWRIGHT_MODULE=/path/to/playwright \
Q_E2E_BROWSER_EXECUTABLE=/path/to/chromium \
node apps/web/scripts/verify-learning-lab.mjs --dynamic-only
```

Windows can use `Q_ENGINE_PYTHON` and `Q_E2E_BROWSER_CHANNEL` in PowerShell instead. The harness uses only isolated loopback services and produces local ignored outputs. The scope stops at the two-state and BSM-delta simulation; PDE derivation, sophisticated execution, genuine dated submissions, timed reassessment, cross-device journal migration and market evidence are not established.
