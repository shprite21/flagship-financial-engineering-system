# Flagship Financial Engineering System architecture

The [engine roadmap](engine-roadmap.md) maps 45 capabilities to their source code, external references and acceptance criteria. The [macro and regime validation report](macro-regime-validation.md) records the two implemented research workflows and their measured results.

The [unified implementation directive](unified-implementation-prompt.md) orders the next releases. The [dated allocation study](dated-allocation.md) documents the implemented membership queries, survivorship laboratory, historical policy comparison and first FYERS publisher contract.

Research evidence includes an NSE session inspector and a 70-session raw-price comparison for the ten-stock momentum cohort and its ETF benchmark through December 11, 2026. The offline audit can compare a captured FYERS archive or a proposed paper reference with the exchange records. [NSE session audit](nse-session-audit.md)

The [published profitability study](published-profitability.md) links each monthly rank to a dated SEC filing. It uses the existing whole-share account with an explicit monthly decision schedule. The [historical forecast lesson](learning-workstation.md#hidden-markov-forecasts) connects individual HMM probabilities and their outcomes to the archived six-equity study.

Research projects also use the existing SQLite event journal to check for prior holdout access across projects. The project API, terminal, Markdown report and ZIP expose exact reused-session counts and identify potential overlaps on different data versions. The disclosure is fixed at reveal. [Prior holdout exposure](single-strategy-lifecycle.md#prior-holdout-exposure)

Research and simulated paper accounts share `ResearchPipeline.decide` for signal generation, allocation, volatility sizing and final exposure limits. The paper adapter builds the decision history from received bars and effective splits. Its whole-share fill and cash accounting remain separate. [Research sleeves and decision timing](paper-trading.md#research-sleeves-and-decision-timing)

In Deployments, order-level transaction costs are derived from the verified paper-event journal. The report retains the first eligible opening quote when supplied, exposes gaps, and reconciles partial fills and terminal unfilled shares in the account currency. [Paper transaction costs](paper-trading.md#order-level-transaction-costs)

Flagship Financial Engineering System is the single active system. Open Research evidence for the four module workbenches and the retained study results. Historical `q21`, `flagship` and `evidence` identifiers preserve compatibility with stored data, imports and scripts. The earlier standalone projects remain references; new capabilities belong here.

## Service boundaries

| Component | Responsibility |
| --- | --- |
| `apps/web` | React/TypeScript interface, research views, browser workspace state and typed transport. |
| `apps/web/lib/quant.ts` | Daily indicators and historical share accounting, executed through the gateway worker for integrated backtests. |
| `apps/web/lib/paper.ts` | Separate local account-simulation rules; not a live execution service. |
| `apps/engine/paper` | Persistent prospective paper accounts, scheduling, frozen strategy adapters and daily/minute modeled execution. See [paper trading](paper-trading.md). |
| `apps/gateway` | Loopback integration service, provider access, dataset persistence, bounded Node computation and Python lifecycle. |
| `apps/engine` | Python research, portfolio allocation, validation, immutable artifacts and simulations. |
| `apps/engine/qmodules` | Company-report evidence, local semantic retrieval, optional AI/news adapters and the native synthetic economy; all use Flagship's existing research queue/store. |
| Broker adapters | User-authenticated read-only account access, separate from signal generation and backtesting. |

The web development proxy forwards `/integrations` to the gateway on `127.0.0.1:5274`. The gateway owns Python startup on an ephemeral loopback port with a private token, including its background paper runner. One bounded shared executor admits up to three queued/running Python calculations; a separate bounded Node worker handles terminal daily backtests. Overload is reported rather than silently admitting unlimited work.

## Research and data

The [India manual trading workspace](india-manual-trading.md) runs in the flagship engine and reads this checkout's immutable datasets and research runs. The [readiness report](india-research-readiness-report.md) records the GPU replay, execution assumptions and outstanding market-data requirements.

```mermaid
flowchart TD
    UI[React research, account and paper workspaces] --> Gateway[Loopback Node gateway]
    Gateway --> Node[Bounded TypeScript daily backtester]
    Gateway --> Engine[Token-authenticated Python service]
    Gateway --> Adapters[Read-only broker and market data adapters]
    Engine --> Queue[Bounded research executor]
    Engine --> Ledger[Private investment ledger and reconciliation]
    Engine --> Paper[Prospective paper runner]
    Queue --> Inputs[Frozen price panels, macro vintages and synthetic scenarios]
    Inputs --> Models[Pricing, curves, stochastic models and econometrics]
    Inputs --> Research[Factor and regime estimation]
    Research --> Alloc[Portfolio construction and tail budgeting]
    Alloc --> Accounts[Cash-constrained next-close simulator]
    Models --> Store[Immutable local results and replay inputs]
    Accounts --> Store
    Ledger --> StorePrivate[Private snapshots and reports]
    Paper --> PaperDB[Separate paper account store]
    Store --> UI
    StorePrivate --> UI
```

The expanded numerical workbench registers actions in `qresearch/service.py`. The replay command uses the same action contracts, verifies source fingerprints and reconstructs frozen inputs. Macro replay reads captured pages. Factor and allocation comparisons share the pre-existing whole-share account. Descriptive price, rate and process scenarios do not require broker connectivity. [Research report](../research/allocation/README.md) · [Macroeconomic availability and revision dates](macro-research.md) · [Stochastic processes](stochastic-models.md)

Personal portfolio owns the independent private investment ledger under `.data/personal-portfolio/`. Its six terminal sections use the existing authenticated engine bridge and bounded research executor. Statement previews, confirmed events, reconciliations and immutable reports remain local. [Architecture, import flow and research conventions](personal-portfolio.md)

Provider choice is explicit: Yahoo, Massive, imported CSV and seeded synthetic sources are available according to workflow. Provider-specific cache pointers and immutable dataset versions prevent silent substitution. Credentials remain in backend configuration or session memory.

Portfolio engineering hosts strategy research. Allocation replay is a separate dashboard in the Develop menu. Research runs preserve inputs, parameters, code identity and results; later edits create new studies. The Strategy Survival pipeline extends existing engines with independently visible integrity, robustness, statistical and forward-evidence layers. See [methodology and limits](strategy-survival.md).

Research projects adds a versioned single-strategy investigation over those services: thesis/literature, exact dataset, development trials, Survival, a reserved final segment, immutable strategy freeze, existing forward/paper records and a 21-section report. It uses the existing executor and immutable Survival registry. Research and prospective paper share the portfolio weighting adapter. See [lifecycle architecture, API, migration and limits](single-strategy-lifecycle.md).

Learning lab is the default workspace. Its bundled reference comes from the same Python action used for new experiments. The curriculum graph and browser journal link explanations, predictions, job IDs and dated assessment evidence. [Architecture, use and verification](learning-workstation.md)

Research projects reads the existing immutable project GET response. Curve overlays require matching full/development data fingerprints, evaluation dates, engine source and account conventions, with an explicit initial NAV. Failed or incompatible trials retain descriptive columns. Project capture/trial/validation/reveal/freeze/forward guards reject conflicting partitions of identical dataset bytes while preserving old artifacts. See [finalization and verification](v2-finalization.md).

The terminal daily engine, portfolio-weight backtester, strict daily engine, bar lab and event simulations retain distinct accounting conventions. See [operations](flagship.md) and [data behavior](real-market-data.md). Generated synthetic observations are labeled and do not represent exchange sessions or live prices.

Company intelligence and Economy lab consolidate the remaining independent project capabilities. [Company intelligence](company-intelligence.md) freezes report bytes and page text, provides reproducible lexical search and model-identified local semantic indexes, and gates optional AI/news calls on explicit backend configuration. [Economy lab](economy-lab.md) runs the original native CPU model with per-step accounting checks and measured scaling studies. Neither module changes strategy accounting or execution permissions. The [consolidation audit](quant-consolidation.md) maps every source project to its Flagship destination.

## Strategy development

Custom strategy projects live in ignored `.data/codex-development/<project>/workspace` repositories. The gateway snapshots source before and after development turns and parameter changes. These projects are separate from fixed-template backtests; arbitrary development code is not loaded into the gateway or promoted to execution.

The local Codex integration uses scoped development permissions and strips credential environment variables. Native Windows read isolation has limitations; it is not a complete filesystem security boundary. Broker credentials must never enter browser state, logs or research context.

## Persistence and provenance

Local market snapshots and results live under `.data/market`; integrated research records use `.data/flagship`. These stores and any historical migrations are private local state and are absent from a fresh clone. Tests use explicit fixtures or isolated temporary stores.

The source manifests retain origin identifiers and hashes for migration verification. Historical source implementations are preserved where required by imports and reproducibility. Reproducing an old artifact may require its original code and dependency fingerprint.

## Execution boundary

Live orders and manual terminal paper fills remain disabled. Daily history is not an executable quote feed. Production risk, compliance, settlement, session controls, broker reconciliation and approval services must exist before live execution is considered. Research validation does not grant execution permission.

The separate systematic paper service accepts explicitly configured raw-data feeds with calendar, settlement and corporate-action metadata. It never promotes historical caches to live feeds. Provider selection and custom-worker configuration remain prerequisites; no provider or isolated worker is claimed connected by installing the code. The local gateway starts the runner independently of browser tabs.

## Build and validation

Use Node.js 24+ and Python 3.12+. Install web dependencies through `npm run install:ci` in `apps/web`, and Python dependencies through `setup-flagship.ps1` at the root. Keep both dependency locks, test fixtures, third-party license files, the Sites hosting manifest and Vite Sites plugin.

Run the web quant/contract tests, TypeScript checking, production build, Python tests and gateway tests as documented in the [README](../README.md). Quantitative changes require independent numerical invariants and edge cases, including future-data perturbations, costs, cash and corporate actions.
