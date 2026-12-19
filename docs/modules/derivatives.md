# Derivatives Pricing & Market Making

[Flagship Financial Engineering System](../../README.md#four-system-research-results) · [Research review](../four-system-results.md#derivatives) · [Run the study](#run-the-study)

The simulator follows a dealer from option valuation through quoting, customer fills, inventory hedging and liquidation. **Cost-aware quotes earned positive mean cash P&L in two synthetic validation groups.** The same policy lost money when prices jumped and customers traded more aggressively.

## Synthetic validation

Each group contains 48 paths of 780 events. The candidate and fixed-quote controls face the same underlying prices and customer draws. All positions close at modeled prices with fees and slippage.

| Scenario | Fixed hedged mean | Cost-aware mean and 95% interval | Residual delta RMSE |
| --- | ---: | ---: | ---: |
| Group A | −$8,559 | **+$1,734** [+$1,475, +$1,982] | 72.0 shares |
| Group B | −$8,590 | **+$1,641** [+$1,430, +$1,856] | 72.6 shares |
| Adverse flow and jumps | −$17,457 | −$1,346 [−$1,633, −$1,073] | 75.1 shares |

The stress test reuses the 96 seeds. The worst 5% of paths lost $4,159 on average, exceeding the $3,000 limit. Low delta exposure offered little protection against customers trading on stale quotes. Halving customer willingness to cross the spread reduced mean profit to $102.

## Pricing and execution

| Component | How it works |
| --- | --- |
| Underlying | Simulate stock prices using geometric Brownian motion, with separate jump and volatility stresses. |
| Valuation | Compute Black–Scholes prices and Greeks. Delta measures the change in option value for a small change in spot. |
| Quotes | Set a spread using estimated premium moves and hedge costs. Tilt quotes with inventory and display up to three contracts per side. |
| Customer flow | A customer trades only when the quote clears a simulated reservation price. Wider spreads can reduce fills. |
| Hedge | The selected policy triggers at 90 shares of delta and targets 40 residual shares. Hedge orders become eligible at the next event. |
| Accounting | Track fees, stock slippage and margin. Liquidate options and stock before measuring terminal cash less initial cash. |

The policy was selected on 24 development seeds. [Study source, frozen policy and reproduction](https://github.com/shprite21/flagship-financial-engineering-system/tree/4ae0f8b415c9f557e1a4a733963e9f0d5bf9799d/research/engine-improvements/market-making) · [Runtime differences](../four-system-results.md#derivatives)

## Pricing checks and original hedge experiment

The earlier experiment marked open positions at the final event. Its customer model and accounting differ from the cash results above.

The terminal prices European options in Python and C++, computes Greeks, and simulates a dealer quoting to stochastic customers. A hedge target becomes eligible at the following event. Cash, collateral, fees, slippage and whole-unit positions constrain fills. The pricing check measured a maximum put–call parity residual of 1.42 × 10⁻¹⁴ across 30 cases. [Pricing](../../apps/engine/qresearch/options.py) · [C++ implementation](../../apps/engine/qresearch/cpp/) · [Dealer simulation](../../apps/engine/qresearch/option_simulation.py)

Does discrete delta hedging reduce inventory risk enough to offset execution costs? Across 64 paired synthetic paths of 780 events, mean residual delta RMSE fell from **482.57 to 219.99 shares**. Mean terminal marked P&L fell from **−$1,458 to −$2,836**. Hedge fees averaged $509 per path and hedge slippage averaged $1,017. The paired 95% bootstrap interval for the reduction in delta RMSE was 241.52 to 283.42 shares. Open positions were marked at the final event. This experiment measures risk and cost under the specified customer-flow model. [Parameters, results and reproduction](../../research/execution/README.md) · [Machine-readable measurements](../../research/execution/model-results.json)

## Run the study

Open **Research evidence → Derivatives pricing and market making → Open workbench** to run the hedging experiment, price options or compare the Python and C++ implementations. The [CUDA pricing lab](../../research/labs/cuda-pricing/) also prices European calls by Monte Carlo.

For a local run, follow the [terminal setup](../../README.md#run-the-terminal). From the repository root, use the engine environment to verify the saved performance ledgers across all four systems.

```powershell
apps/engine/.venv/Scripts/python.exe research/performance/verify_results.py --metrics-only
```

The verifier covers the archived hedge experiments. For the cost-aware cash study, use the pinned study source above and run development before validation.

To study sampling uncertainty and hardware cost, use the Learning lab's numerical pricing comparison alongside the retained CUDA experiment. At 100,000 terminal payoffs, 30 FES control-variate estimates had price RMSE 0.00804. The original plain CUDA estimates had RMSE 0.03893 under the same contract and payoff budget. The lab includes the raw trials, a runnable comparison using the FES engine, and the architectural criteria for adding a native worker. [Monte Carlo study](../../research/labs/cuda-pricing/README.md)
