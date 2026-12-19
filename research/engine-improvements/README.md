# Four-engine research upgrades

These are offline studies against the FES research checkpoint `bdbf431`, not
live trading features. They leave the original studies and their reported
results intact. An improved metric is not automatically a profitable strategy
or permission to deploy.

| Engine | Published reference | Promotion gate |
| --- | --- | --- |
| Regime allocation | Fixed budgets −0.50 and HMM allocation −0.14 net Sharpe; paired interval crossed zero | Positive net return and Sharpe on an unexposed chronological sample, against unchanged controls and conservative cost assumptions |
| Cointegration | KO/PEP failed all ten training screens; cash, no measurable trading return | Training-only eligibility and tuning, positive net return relative to cash on a separate sample, enough completed trades, and cost stress |
| Option market making | 64 synthetic paths: 483 → 220 shares delta RMSE; marked net P&L −$1,458 → −$2,836 | Positive cash-close-out P&L on prespecified synthetic paths with inventory/risk bounds; explicitly conditional on the customer-flow model |
| Portfolio risk | 75/1,508 95% VaR breaches; $2,461 realized mean breach loss versus $1,779 forecast ES on those dates | Improve paired joint VaR/ES forecast loss, check coverage, and narrow severity bias; never interpret this as profit |

## Evaluation rules

- Keep the baseline and candidate on the same eligible events within each
  comparison. Lock the universe, timing, execution assumptions and evaluation
  before revealing an unexposed test sample. A previously published sample is
  diagnostic only.
- Include commission, slippage and, as relevant, borrow and close-out. Report
  zero activity, failures, uncertainty and sensitivity; do not rerun unseen
  seeds, instruments or windows just to obtain a positive figure.
- Tag evidence as historical reference, historical proxy, synthetic or
  prospective. Do not substitute evidence from one category for another.
- Do not store the private reference panel or redistributable copies of
  external market data here. No broker connection or order execution.

## Findings and next tests

- **Regime:** [fixed-fill sleeve netting](regime/README.md) is an execution-cost
  counterfactual, not a changed HMM or new alpha. It reconciles toy and engine
  ledgers; the published daily aggregates cannot identify signed same-asset
  offsets. The repository's previous [cadence study](../performance/REPORT-v1.md#2--regime-allocation)
  already found **0.592 Sharpe and +3.03% CAGR** at 5 bp one way on the
  previously inspected 2021–2025 panel. The paired mean interval included zero,
  and the HMM trailed the matched static allocator when both targeted 5%
  volatility. That is not an outcome of the netting upgrade.
- **Cointegration:** [same-issuer share classes](cointegration/README.md)
  supply a more defensible candidate universe than industry resemblance alone.
  Selection has a cost-stressed development gate and a separately registered
  holdout; it can freeze cash. There is no measured positive market return
  until an authorized panel and a registered test are supplied.
- **Market making:** on the two frozen 48-path synthetic families, the
  challenger averaged **+$1,734** and **+$1,641** after modeled fees,
  slippage and hypothetical closing costs. The high-volatility jump case
  averaged **−$1,346** and failed the stress gate. This is an improvement
  within the declared synthetic model, not evidence of robust or live profit.
- **Risk:** the public industry-portfolio proxy checks out-of-period
  generalization, not the private five-stock book. The 2026 primary FHS
  variant moved 95% VaR breaches from **2.87% to 5.26%**, but increased the
  joint VaR/ES loss by **0.042**; the paired interval crossed zero. No
  promotion. See the [fixed protocol](risk/PROTOCOL.md).

Run the four focused test suites with `python -B research/engine-improvements/check.py`
after installing the repository's locked engine dependencies. Run each
study's documented entry point to reproduce or extend its evidence.
