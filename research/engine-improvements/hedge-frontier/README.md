# Synthetic dealer-book hedge frontier and matched pricer benchmark

**Research only.** These two offline experiments do not change FES's pricing, market-making,
broker interfaces, or execution permissions. They use no market data or paid services. No
candidate is selected, deployed, or represented as a profitable trading policy.

## Hedge band: price the trade-off, not the spread edge

The previous [frozen market-making study](https://github.com/shprite21/flagship-financial-engineering-system/tree/4ae0f8b/research/engine-improvements/market-making)
mixed quote width, endogenous customer crossing and the stock-hedge band. Its favorable
synthetic results did not survive the adverse regime. Here the sold/bought option contracts
and underlying paths are shared across every hedge arm, deliberately removing both quoting
and customer-response choices. This is a fixed dealer inventory experiment, not a new
market-making simulator or validation of the earlier profits.

- Freeze 128 independent synthetic paths, 156 events, seed **917405**, and six hedge arms:
  0, 15, 40, 90, and 180 share bands, and no stock hedge. Simulate a common base and
  triple-stock-friction comparison, plus 1.6× realized volatility with one balanced-sign
  4.5% deterministic-size log shock per path. The pricing model remains at 22% volatility.
- Precommit five signed synthetic option fills per path at the same theoretical mark and
  option fee across all arms. We neither estimate customer flow nor infer fill eligibility
  from prices. The actual FES whole-share, cash-constrained `Account` handles inventory and
  reserves. If it rejects a precommitted option fill, stop the study rather than silently
  compare different books. Separate diagnostics count stock rejections, reserve breaches,
  and terminal defaults.
- Observe net stock-equivalent delta after the event. If it exceeds the band, issue a
  whole-share adjustment toward that band, to be processed at the **next** event, before the
  next scheduled option flow. A wider band is not guaranteed to hold between executions.
  Each stock adjustment incurs 0.5 bp fee on the modeled fill price and 1 bp adverse
  slippage at reference cost. The three-times-friction case changes both to 1.5/3 bps.
- Assume full terminal liquidation before expiry. Close options at a synthetic external
  bid/ask, including a $0.02 closing fee per contract; close stock at the same costed stock
  terms as all other stock fills. Terminal cash P&L subtracts starting cash. No terminal
  account positions are marked as if executable at midpoint. This assumed full package
  close is not observed fills or actual expiry exercise. No borrow, financing, impact,
  queue model, competitor quotes or liquidity capacity is inferred.
- Minimize three distinct quantities: mean stock friction (including terminal liquidation),
  sample standard deviation of terminal **fee-adjusted** cash P&L, and ES95 of terminal
  losses. ES weights exactly 5% empirical probability, including a fraction of the last
  loss where required (6.4 path-equivalents with 128 paths). Positive loss is the adverse
  sign. The point frontier marks an arm dominated only if another has no larger value on
  any of these metrics and a smaller one on at least one. Mean cash P&L is descriptive;
  it is not an objective or threshold.
- For each metric, report arm-minus-band-0 estimates and pointwise 95% percentile intervals
  over 2,000 whole-path bootstrap resamples. Each comparison reuses **the same** path IDs
  and recomputes both risk statistics in each paired resample. These intervals only
  quantify Monte Carlo variation under the synthetic design; the tails are sparsely
  sampled and neither adjusted for multiplicity nor representative of market downside.

Observed matched scenario (synthetic currency units per path, not returns):

| Arm | Mean stock friction | Terminal STD | ES95 loss |
| --- | ---: | ---: | ---: |
| Band 0 | 8.05 | 25.15 | 60.69 |
| Band 15 | 5.54 | 35.40 | 85.07 |
| Band 40 | 3.70 | 72.45 | 174.25 |
| Band 90 | 1.97 | 112.50 | 275.81 |
| Band 180 | 0.21 | 184.89 | 443.36 |
| No stock hedge | 0.00 | 201.91 | 541.10 |

All six points are nondominated in each of the three scenarios: lower friction came with
more dispersion/tail loss. Even band 0's ES rose to **75.81** at triple friction and
**201.19** under volatility/jump stress; unhedged stress ES was **1,572.75**. The band-15
minus band-0 ES interval in the matched scenario was **[10.22, 37.37]**, not an overall
welfare dominance finding. The common-book fixture had no stock rejections, reserve breaches,
or terminal defaults. See the [full aggregate receipt](observed-frontier.json).

## Same-workload pricer benchmark

The existing optimized C++ FES binary and a Python worker consume **exactly the same encoded
5,000-row packet** and return option price plus five Greeks in the same shape. Seeded calls
and puts include expiry, zero volatility, forward kinks, near-expiry and deep moneyness,
plus a known independent analytical call/put fixture. Explicit absence must match field by
field. Stable outputs are checked on every launch, with per-field tolerances
\(10^{-8}+10^{-9}|\text{Python reference}|\). No timing is reported if parity fails.

Five fresh subprocesses per backend each perform five sweeps, alternating which backend
launches first. Report the median of the four later sweeps per launch for warm compute
(including result containers). The native routines and Python kernel arrange their
intermediate calculations and containers differently; identical workload means identical
input/output contract, not matching instruction counts. Also report the independent
per-launch wall time from initiating the subprocess through receiving its output, the
nonsweep portion (process startup, imports, parsing, serialization, exit and pipe cost
jointly), and host-side JSON decoding. Compiler setup and shared input preparation are
timed separately. None of these are browser/service or machine-wide guarantees.

Observed one shared Linux cloud session, Python 3.12.16, NumPy 2.3.5, g++ 14.2.0
`-O3 -std=c++17`:

| Measurement | Python | C++ |
| --- | ---: | ---: |
| Median warm pricing sweep (5,000 prices + Greeks) | 37.61 ms | 0.98 ms |
| Median fresh subprocess wall (five sweeps) | 513.39 ms | 65.06 ms |
| Median nonsweep subprocess portion | 317.60 ms | 57.99 ms |
| Median host JSON decode, after capture | 15.75 ms | 15.42 ms |

Fresh native build/setup took **2.01 s**, cached compiler probe **2.82 ms**. Shared input
generation and encoding took **82.27 ms** and **33.19 ms**, measured once each. Parity max
absolute price error **5.68×10⁻¹⁴** and max across all six outputs **2.27×10⁻¹³**; null
Greeks matched. Individual timers vary with the shared load; do not add separate medians
or infer users' Windows timing. See the [benchmark receipt](observed-benchmark.json).

## Reproduce

Run in a local FES Python environment with NumPy, Pydantic, and either the project Zig C++
toolchain or a system g++/clang++:

```bash
python -B research/engine-improvements/hedge-frontier/frontier.py
python -B research/engine-improvements/hedge-frontier/runtime_benchmark.py
python -B -m unittest discover -s research/engine-improvements/hedge-frontier -v
```

The hedge receipt is aggregate-only and content-addressed, with source, version, seed and
common tape fingerprints; reproduce exact output in a matching runtime. The benchmark
writes no persistent binary and retains compiled identity, workload and output hashes.
Timers are observations, not bit-replay assertions. Only the 5,000-row configuration is
timed here, not every batch size or FES install. Native Windows was not exercised.
