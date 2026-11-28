# Private wealth under alternative allocation rules

In **Manage → Personal portfolio → Research**, choose an opening session under **Actual and alternative allocation wealth**. The account's as-of date sets the last close. The panel shows five INR wealth paths, net P&L after external flows and simulated trading costs. **Save research report** freezes the private inputs, policy settings, positions traded, decisions, cash flows, source identity and result hash locally. The exported manifest replays in the recorded environment. [Private report workflow](personal-portfolio.md)

## Common economic experiment

Each alternative receives the reconstructed whole-account opening NAV as a cash endowment and every subsequent external flow on its actual ledger date. Earlier contributions are already represented in opening NAV. Actual wealth is the reconstructed account, including its opening holdings, unallocated cash, settlements, taxes, investment income and observed trading costs. Hypothetical portfolios start in cash and establish their first positions at the next eligible close. This evaluates alternative uses of the same capital. Liquidating the actual opening holdings would entail additional taxes, costs and timing.

The opening-date listed stocks and ETFs form the fixed policy universe. Future acquisitions cannot enter policy estimation. The actual household account may also hold mutual funds. The four investment policies share that universe so that differences between them isolate the allocation rule. The passive policy is a constant-mix benchmark of that basket. The existing **Performance** workspace separately supports imported NIFTY TRI reference indices and matched cash flows.

| Policy | Decision rule |
|---|---|
| Actual | Observed/reconstructed INR closing wealth for every evaluation session |
| Passive equal weight | Allocate 90% equally across the opening basket, reserving 10% cash |
| Mean–variance | Long-only simplex optimizer with 20% diagonal covariance shrinkage, 75% expected-premium shrinkage and risk aversion 8. Invest 90% of NAV |
| Tail budget | Scale the pooled mean–variance allocation until empirical one-session 95% expected shortfall is at most 2% of NAV at refit |
| Regime-conditioned tail budget | Use the two-state predictive stress probability to reweight the formation scenarios, re-estimate the allocation and apply the same 2% conditional tail budget |

All model fits use 80 prior close-to-close returns through the decision close. Parameters refit every 21 sessions. Daily whole-share targets use the latest weights, closing wealth and tradable raw prices. Execution at the next close includes 3 bp adverse slippage and 2 bp commission on the fill price. Sales settle after one subsequent exchange session. If purchase funding is insufficient, buys scale pro rata and round down to whole shares. Gross market capacity at the closing price is a modeling assumption. Cash earns zero. The tail budget bounds estimated risk at the refit and cannot guarantee realized losses. [Allocation mathematics and implementation](../apps/engine/qresearch/allocation_study.py)

Subsequent session-day contributions and withdrawals post at close after fills. Off-session flows post to cash on the actual date and precede the next execution. Pending quantities stay frozen. A withdrawal that exceeds available settled policy cash makes the comparison unavailable. Reported investment P&L equals final wealth less opening NAV and cumulative net external flows.

## Evidence requirements

The selected period needs a supplied or supported exchange-session grid, a positive, fresh whole-account NAV on each session, and 2–12 eligible holdings at the opening. In-window ledger issues, differing/unavailable statement checks, additional opening balances or economic reversals prevent a five-way comparison. The model requires point-in-time decision-close return levels throughout formation and evaluation and raw closes on evaluation dates. Explicitly late publications are excluded. For listed marks without a publication timestamp, the supplied close is assumed available that evening for next-session modeling. This is a retrospective study subject to that availability convention.

Basket corporate actions during evaluation require verified security-level unit or per-share cash events. The current calculation admits windows where raw and total returns agree to the declared numerical tolerance and no basket distribution, reorganisation or split is recorded. The panel reports missing coverage or unsupported action windows. It displays no partial performance ranking.

## Reproduce the public example

From the repository root, run the following in PowerShell.

```powershell
.\apps\engine\.venv\Scripts\python.exe research/personal-portfolio/counterfactual_demo.py
```

The example builds a fictitious two-stock ledger, a synthetic weekday grid and seeded prices. It calls the same private report calculation as the terminal. Across 50 synthetic closing observations from April 24 to July 2, 2002, all five paths begin at ₹26,838.77521. A ₹3,000 contribution and a ₹250 withdrawal give net contributions of ₹2,750 during the window.

| Synthetic portfolio | Ending investment P&L, INR |
|---|---:|
| Fictitious account | +65.14 |
| Passive equal weight | +398.67 |
| Mean–variance | +534.68 |
| Tail budget | +534.68 |
| Regime-conditioned tail budget | +280.84 |

Here the pooled tail budget did not change the optimizer's trades. These figures demonstrate the accounting and eligibility rules under a synthetic path. The shareable example contains only generated positions, prices and flows. [Demo runner](../research/personal-portfolio/counterfactual_demo.py) · [Hand-valued cash, fees, settlement, causality and replay tests](../apps/engine/tests/test_personal_counterfactual.py)
