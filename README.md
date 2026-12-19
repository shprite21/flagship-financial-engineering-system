# Flagship Financial Engineering System

[![Windows verification](https://github.com/shprite21/flagship-financial-engineering-system/actions/workflows/research-verification.yml/badge.svg?branch=dot%2Ffes-review-reproducibility-20261219)](https://github.com/shprite21/flagship-financial-engineering-system/actions/workflows/research-verification.yml?query=branch%3Adot%2Ffes-review-reproducibility-20261219) [![Linux verification](https://github.com/shprite21/flagship-financial-engineering-system/actions/workflows/linux-verification.yml/badge.svg?branch=dot%2Ffes-review-reproducibility-20261219)](https://github.com/shprite21/flagship-financial-engineering-system/actions/workflows/linux-verification.yml?query=branch%3Adot%2Ffes-review-reproducibility-20261219)

A financial engineering terminal for testing signals, valuing derivatives and bonds, and comparing portfolio policies after execution costs. A React workbench connects through a loopback gateway to bounded Python research and TypeScript backtesting services. The experiment registry stores exact model inputs, source fingerprints and results. The prospective paper simulator and private investment ledger use separate accounts. [Architecture and data flows](docs/implementation.md)

## Monument — Powered by FES

The [Windows developer host](apps/desktop/README.md) builds against the same local frontend. Windows Application Control blocked native launch of the unsigned preview. The [browser preview](docs/monument-chain.md#local-preview-of-the-production-build) remains available for synthetic replay.

Use **Data access** in the black Monument workspace to restore an unchanged synthetic snapshot or preview NIFTY strike coverage offline. FYERS exchange data is restricted for these workflows under [API terms §11](https://fyers.in/terms-and-conditions-api). [Reviewed scope and next checks](docs/monument-chain.md#provider-review-on-17-december-2026)

Open [Monument](http://127.0.0.1:5273/monument) after starting the terminal. The **synthetic NIFTY 50 replay** lets you select contracts, inspect two-sided IV and Greeks, interrupt and restore a quote, compare saved observations and export a reproducible snapshot. Execution is disabled. [Setup, assumptions, API and replay](docs/monument-chain.md)

Select a call or put and choose **Replay charts** to [compare a synthetic hour](docs/monument-chain.md#linked-chart-replay) of index or futures marks with its premium. Try the late receipt at minute 17, then export the hour for offline verification.

Choose **Market breadth** on a complete chain to [compare two fictional +0.5% index moves](docs/monument-chain.md#market-breadth). In one, 42 stocks rise. In the other, only eight do. Select a heatmap cell to inspect the trades behind a contribution or delay the largest member’s closing trade to see what remains unexplained.

Open **Correlation lab** to [compare implied and realized correlation](docs/monument-chain.md#correlation-lab) in those synthetic baskets. Inspect individual pairs, switch maturities, delay a member or simulate how much diversification 50 equal stocks provide. All calculations are descriptive and execution stays disabled.

At minute 30 choose **Spot forecast** to [compare three distribution forecasts](docs/monument-chain.md#spot-forecast) for the synthetic index. Reveal later closes to see which predictions matured. The chart stays at the original forecast time. You can save the forecasts and the scored review separately.

Choose **Signal breakdown** inside the forecast to [inspect five-minute momentum](docs/monument-chain.md#signal-breakdown) and see why the replay abstains. In the separate manual example, changing the component weights shows how much opposing inputs cancel.

Open **Volatility lab** from the same inspector to [compare two expiries](docs/monument-chain.md#volatility-lab), inspect implied volatility between them and check fitted premiums against bid and ask. The desktop study uses simulated quotes and reserves five strike pairs per expiry to measure fitting error.

Use **Capture log** to inspect or reopen a snapshot from a [scheduled offline replay](docs/monument-chain.md#scheduled-offline-replay). **NSE reports** shows [historical coverage](docs/monument-chain.md#historical-derivatives-coverage) from 91 archived derivatives reports, including expiry counts, unpaired strikes and actual acquisition times. No exchange quotes enter the synthetic grid.

## Research capabilities

**Learning lab** opens with a worked European put–call parity experiment. Derive the identity, vary the contract terms, compare pricing methods and test your own expiry ledger. Saved jobs export their calculation source and replay inputs. [Use the lab and inspect verification](docs/learning-workstation.md)

- **Numerical finance.** European and American valuation, implied-volatility quote surfaces, delta and delta–gamma hedge experiments, seven stochastic processes, and bootstrapped bond curves with rate shocks. [Numerical methods and empirical curve validation](research/allocation/figures/README.md)
- **Signals and validation.** Momentum, reversal, cointegration, price and published factors, regime and macro exposures, chronological model validation, and purged ridge training. [Research workflow](docs/research-upgrade-report.md)
- **Portfolio and risk.** Constrained portfolio designs, rolling tail budgets, simulated loss distributions, coverage tests and historical stress windows. [Tail-risk study](docs/tail-dependence.md)
- **Data and investment accounting.** Frozen dated market panels, macro vintage selection, statement reconciliation and cash-flow-matched comparisons. [Market panel conventions](docs/normalized-market-panel.md) · [Personal comparisons](docs/personal-counterfactual.md)

## Research results

**NSE momentum reference.** A ₹100,000 strategy on ten historically selected equities earned a walk-forward Sharpe of 0.68. Tripling assumed trading costs reduced its development return to −6.97%, triggering the mandate's rejection rule. The trial, reserved-period evaluation and Strategy Survival report replayed from the private project export. [NSE evidence and reproduction](docs/nse-momentum-reference.md)

**Historical Nifty 50 membership.** Inspect GAIL leaving and Tata Consumer Products entering at the March 31, 2021 open. The reconstructed index matched all 50 ISINs in four dated rosters withheld from the calculation. Search for **March 2021 reconstitution** in the experiment index. [Sources, dates and replay](docs/dated-allocation.md#nifty-50-reconstitution-in-march-2021)

**Dated macro allocation.** FES compares static, macro-only, regime-only and combined policies across three 2020 windows that include Exxon's removal from the Dow. All four policies use the same eligible names and trading costs. ALFRED vintages independently reproduce nine payroll estimates. The combined policy lost less than static exposure in all three windows, but its paired 95% interval includes zero. Open **Advanced research → Compare dated Dow energy policies** to inspect each decision. [Results, coverage and replay](docs/dated-allocation.md) · [Unified implementation prompt](docs/unified-implementation-prompt.md)

**Regime-conditioned allocation under a tail-risk budget.** On the same six US equities, seven long-only policies used identical next-close execution and costs across 1,255 out-of-sample sessions. Regime conditioning increased net Sharpe from 0.870 to 0.927 relative to a pooled tail-budget control. The paired 95% interval for the difference was −0.135 to +0.235, and equal weighting earned 1.461. The published wealth and risk ledgers can be checked offline. [Technical research report and reproduction](research/allocation/README.md) · [Repository integration assessment](docs/repository_integration_assessment.md)

| Module | Comparison | Measured finding |
| --- | --- | --- |
| [Regime-Switching Trading System](docs/modules/regime.md) | Filtered three-state HMM against equal strategy budgets, 2021–2025 | Net Sharpe −0.14 vs −0.50. HMM CAGR −0.85%, maximum drawdown −11.99%, annual traded notional 25.99× equity. |
| [Cointegration-Based Statistical Arbitrage](docs/modules/stat-arb.md) | Nested spread selection against fixed thresholds, 2021–2025 | KO/PEP failed the formation screen in all ten folds. Both policies stayed in cash. Sharpe is undefined. |
| [Derivatives Pricing & Market Making](docs/modules/derivatives.md) | Delta hedge against unhedged inventory across 64 paired synthetic paths | Mean residual delta RMSE fell from 482.57 to 219.99 shares. Mean marked net P&L fell from −$1,458 to −$2,836. |
| [Multi-Asset Risk Simulation](docs/modules/risk.md) | Trailing one-day 95% VaR against 1,508 subsequent sessions, 2020–2025 | 75 breaches (4.97%). On breach days, realized losses averaged $2,461 vs forecast ES of $1,779 per $100,000. |

The two strategy studies use 1,255 historical sessions from January 4, 2021 through December 31, 2025. The HMM Sharpe difference was +0.36 with a paired 97.5% block-bootstrap interval of [−0.15, +0.86]. The 5 bp case includes 2 bp commission and 3 bp slippage per traded dollar. Rerunning at zero execution cost raised HMM Sharpe to +0.12. Doubling execution cost reduced it to −0.39. Borrow remained 3% annually. These retrospective experiments leave a tradable edge unconfirmed. [Methods, cost reruns and daily ledgers](research/validation/README.md)

**Forward trading evidence.** The November 16, 2026 audit found two demo registrations, zero forward signals or observations, and zero deployments in the two retained local paper stores. No broker receipt was available. The terminal has a prospective simulator and a read-only Alpaca paper receipt exporter. Future track-record claims require dated fills attributable to a frozen strategy. [Execution evidence](research/execution/README.md) · [Store audit](research/execution/paper-store-audit.json)

### December research review

[Evidence and interview derivations](docs/four-engine-review.md) · [Public-data replay input](research/public-replay/README.md) · [Review branch history](https://github.com/shprite21/flagship-financial-engineering-system/commits/dot/fes-review-reproducibility-20261219/)

The public replay uses a pinned French industry-portfolio archive without private prices or broker credentials. It is a retrospective US research proxy, not an exact reproduction of the original private-data studies or a trading signal.

The review adds a turnover sensitivity study, a stat-arb multiplicity and synthetic selection audit, a paired hedge risk-cost frontier and equivalent-input C++/Python timing comparison, and additional VaR/ES diagnostics. Read the linked results before quoting them. No default strategy was promoted.

## Run the terminal

Use Windows, Node.js 24+ with npm, and Python 3.12. From a fresh checkout in PowerShell:

```powershell
.\setup-flagship.ps1 -Python python
Push-Location apps/web
npm run install:ci
Pop-Location
.\start-flagship.ps1
```

Open [the local terminal](http://127.0.0.1:5273/). **Research evidence** compares saved results offline. Use **Open workbench** under a module to configure a new experiment. For observed-price studies, import your own dated history or select a supported provider. Synthetic histories are explicitly labeled. The prospective runner uses a separately configured feed, and live order submission is disabled.

**Research projects** records hypotheses, trials, data partitions and candidate freezes. **Portfolio engineering** and **Allocation replay** handle portfolio construction. The advanced research workbench includes a constrained efficient frontier and out-of-sample ARIMA evaluation against a naive forecast. **Company intelligence** and **Economy lab** retain report retrieval and the native agent-based simulation. [Architecture](docs/implementation.md) · [Single-strategy lifecycle](docs/single-strategy-lifecycle.md) · [Portfolio modeling](apps/engine/qresearch/modeling.py)

## Verify or extend a study

The [upgrade report](docs/research-upgrade-report.md) maps each research area to its implementation, empirical results and limitations. **Research evidence → Open workbench → Advanced** opens the numerical actions, including curve construction, stochastic processes, portfolio design, option books and macro vintages. The [source manifest](docs/upstream_source_manifest.json) identifies the external implementations inspected.

**Manage → Personal portfolio** reconstructs a private Groww account from dated statements, reconciles quantities and cash, and compares actual wealth with a cash-flow-matched benchmark. [Historical import and local operation](docs/personal-portfolio.md) · [Reproducible synthetic covariance study](research/personal-portfolio/README.md)

```powershell
python research/validation/verify.py
python research/allocation/verify.py
node --test research/execution/paper-receipt.test.mjs
.\verify-v2.ps1
```

On Windows, verification selects one Node executable in PATH order and checks its
version before running the suite (Node 24 in GitHub Actions, Node 24 or newer locally).
To check duplicate Node paths directly, run `./research/validation/test_verification_node.ps1`.

On Linux or WSL, with Python 3.12, Node 24, Make and a full, separate Linux checkout, use:

```sh
make setup-linux
make verify-linux
```

This verifies the engine, web, gateway, production build and archived derived ledgers. It does not start the native Windows app, read private prices, or contact a broker. For the input download alone, follow the [public replay guide](research/public-replay/README.md).

After building the web app, run `node scripts/verify-desktop-session.mjs` from `apps/web`
with Playwright and Edge installed. It uses an isolated, synthetic-only desktop service,
downloads all four variance-study presets, replays the exports in fresh Python
processes, and audits their scores independently. Its evidence is browser and service
verification, not a native WebView2 launch or evidence of executable trading signals.
Use `Q_PLAYWRIGHT_MODULE`, `Q_E2E_BROWSER_EXECUTABLE`, and `Q_ENGINE_PYTHON` to point
the check at explicit local test runtimes if needed.

The first command independently recomputes the published historical metrics from the included derived daily ledger and checks the source fingerprints. Full price-to-result replay requires the exact private adjusted-close panel. The model studies include the data hash, parameters, code and independent checks. [Strategy replay](research/validation/README.md#reproduction) · [Derivatives and risk replay](research/execution/README.md#reproduce-the-measurements)

Read the [source map](docs/source-map.md) for the migration from the original GitHub projects and the [supplemental labs](research/labs/README.md) for the factor, forecasting, derivatives, stress and company-research tools. Historical migration records use the earlier product name. Compatibility identifiers keep saved artifacts and replay tools readable.


See the [workstation guide](docs/workstation-overhaul.md) for configurable shortcuts, interactive price inspection, verified research workflows and screenshots.
