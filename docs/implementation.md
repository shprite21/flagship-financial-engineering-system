# Flagship Financial Engineering System architecture

The [Windows developer host](../apps/desktop/README.md) starts the existing built frontend and private synthetic service. The service has independent browser and engine-loss checks. Native WebView2 launch, instance activation and operating-system integration await a trusted build. This is an isolated checkout path with no installed-profile writes.

The [engine roadmap](engine-roadmap.md) maps 45 capabilities to their source code, external references and acceptance criteria. The [macro and regime validation report](macro-regime-validation.md) records the two implemented research workflows and their measured results.

The [FES and Monument specification](FES-MONUMENT-MASTER-SPECIFICATION.md) orders current work. The [dated allocation study](dated-allocation.md) documents the implemented membership queries, survivorship laboratory, historical policy comparison and first FYERS publisher contract.

The [17 December 2026 provider review](monument-chain.md#provider-review-on-17-december-2026) supersedes earlier FYERS setup instructions. A shared Python policy blocks the history transport before credentials and refuses new research loads of FYERS archives. The gateway rejects FYERS paper envelopes before reading files. The historical readers and paper calculations remain testable with artificial inputs. Monument discovery is a local preview. Snapshot import sends only a validated fixture selection and digests for exact reconstruction.

The [offline worker](monument-chain.md#scheduled-offline-replay) owns the synthetic schedule. The optional [supervisor](monument-chain.md#supervised-recovery) manages one isolated child, waits for lease expiry after an unexpected exit, then verifies the journal before resuming. The browser reads both journals via the private engine. The independent [NSE report audit](monument-chain.md#historical-derivatives-coverage) uses `data/nse_fo.py`, the pinned aggregate package and a separate read-only endpoint. Historical end-of-day observations cannot refresh a chain, enter a model or unlock simulated execution through that endpoint.

[Monument](monument-chain.md) mounts independently at `/monument` and shares the gateway and Python service. The read-only synthetic chain uses typed instrument versions in `data/index_chain.py`, Parquet partitions and DuckDB history in `data/chain_partitions.py`, the European pricing kernel through `qresearch/index_options.py`, and immutable evidence under `monument/`. It has no link to an order service. Update the pinned engine environment before starting the gateway.

[Linked charts](monument-chain.md#linked-chart-replay) use a separate simulation record referencing the complete versioned chain. Python owns the path, European marks, receipt deadlines, aggregation and indicators in `monument/intraday.py`. The evidence interface in `monument/tape.py` verifies and projects each requested cutoff. The web client validates identity and time ranges before rendering. Simulation never updates quote history, capture schedules or account state.

[Momentum and activity](monument-chain.md#momentum-and-activity) attaches a separate synthetic activity record to a verified chart prefix. The input generator in `data/activity_path.py` owns fictional counters, prior observations and receipt cutoffs. `monument/price_momentum.py` and `monument/replay_flow.py` calculate price, volume and option diagnostics. `monument/momentum.py` binds each result to the exact closed observations, source files, scenario and parent tape. Restoring or exporting a `monument_momentum_v1` record rebuilds it. The desktop validates contract identity, history length, warm-up and counter gaps against the selected chart. Existing tapes, forecasts and accounts remain unchanged.

[Market breadth](monument-chain.md#market-breadth) reuses only the cutoff and ending spot of an eligible synthetic snapshot for a paired counterfactual exercise. The [member contract](../apps/engine/data/index_members.py) checks effective dates, knowledge time and print sequences. The [generator](../apps/engine/data/synthetic_breadth.py) omits receipts beyond the deadline. [Attribution](../apps/engine/monument/breadth.py) calculates both groups with opening free float weights. The [service](../apps/engine/monument/participation.py) stores both inputs, outputs, original snapshot and calculation hashes in one immutable `monument_breadth_v1` record. Restoring a study recomputes the pair. Older versions can ignore this type. No database migration is required. The hypothetical trades never enter quote storage, the replay chart, the five-term composite or a strategy.

The [signal breakdown](monument-chain.md#signal-breakdown) reads the verified frozen forecast book, including when opened from an outcome review. Only its spot history enters the feature calculations. The [Python owner](../apps/engine/monument/attribution.py) stores a separate versioned study with the catalogue, time series, per-window digests, weights, manual inputs and both contributions tables. Every apply action verifies the book and saves a content-addressed result. There are no writes to forecast records or strategy settings. Preserve the book, tape, snapshot, profile and version for recovery. No schema migration is required.

The desktop [spot forecast](monument-chain.md#spot-forecast) takes its issue time from that projection. The service in `monument/forecasts.py` validates the full synthetic tape, passes each available prefix of index closes to `monument/forecast.py` and stores the resulting book before scoring. A separate request binds a later cutoff and matched errors to the original book. The client checks both clocks and the link to the open chart. Both record kinds use the existing immutable evidence store with no schema change. Preserve the matching versions and local profile for rollback. Older readers can ignore these records. No strategy consumes them.

[Volatility lab](monument-chain.md#volatility-lab) pairs a verified local snapshot with a second synthetic expiry at the same cutoff. The Python fit in `monument/smile.py` consumes the existing chain inversions and European pricing kernel. `monument/surface.py` keeps both source packages, calculation identity and result together. Only the study is added to the evidence store. The generated companion never enters quote history. The gateway permits one snapshot ID in the study request and a separate read-only export. There is no strategy, account, broker or execution consumer.

Research evidence includes an NSE session inspector and a 70-session raw-price comparison for the ten-stock momentum cohort and its ETF benchmark through December 11, 2026. The offline audit can compare a captured FYERS archive or a proposed paper reference with the exchange records. [NSE session audit](nse-session-audit.md)

The [published profitability study](published-profitability.md) links each monthly rank to a dated SEC filing. It uses the existing whole-share account with an explicit monthly decision schedule. The [historical forecast lesson](learning-workstation.md#hidden-markov-forecasts) connects individual HMM probabilities and their outcomes to the archived six-equity study.

Research projects also use the existing SQLite event journal to check for prior holdout access across projects. The project API, terminal, Markdown report and ZIP expose exact reused-session counts and identify potential overlaps on different data versions. The disclosure is fixed at reveal. [Prior holdout exposure](single-strategy-lifecycle.md#prior-holdout-exposure)

Research and simulated paper accounts share `ResearchPipeline.decide` for signal generation, allocation, volatility sizing and final exposure limits. The paper adapter builds the decision history from received bars and effective splits. Its whole-share fill and cash accounting remain separate. [Research sleeves and decision timing](paper-trading.md#research-sleeves-and-decision-timing)

In Deployments, order-level transaction costs are derived from the verified paper-event journal. The report retains the first eligible opening quote when supplied, exposes gaps, and reconciles partial fills and terminal unfilled shares in the account currency. [Paper transaction costs](paper-trading.md#order-level-transaction-costs)

Flagship Financial Engineering System is the single active system. Open Research evidence for the four module workbenches and the retained study results. Historical `q21`, `flagship` and `evidence` identifiers preserve compatibility with stored data, imports and scripts. The earlier standalone projects remain references; new capabilities belong here.

The desktop [correlation lab](monument-chain.md#correlation-lab) uses the same two fictional membership cases. [Panel generation](../apps/engine/data/correlation_panel.py) keeps synthesized minute marks and option quotes separate from published chain history. Python owns [realized covariance and simulation](../apps/engine/monument/dependence.py), [matched maturity analysis](../apps/engine/monument/implied_dependence.py) and [reconstruction](../apps/engine/monument/correlation.py). The local evidence store accepts a new immutable `monument_correlation_v1` type without a schema migration. Each record embeds its chain, inputs, calculation identity and outputs. The desktop request selects parameters only. The client validates clocks, dimensions, coverage and matched identity before plotting. No strategy or account reads this study.

The [direction](monument-chain.md#direction-study) and [variance](monument-chain.md#variance-study) studies accept only a training window and synthetic coverage setting. Separate [direction panels](../apps/engine/data/direction_panel.py) and [variance sessions](../apps/engine/data/variance_sessions.py) supply fictional data. Their [direction](../apps/engine/monument/direction.py) and [variance](../apps/engine/monument/variance.py) services share immutable storage. The gateway accepts small local selections and scoped reads. Each service records the protocol before generation, each issue before the next observation and a final study only after scoring all targets. Reopening verifies the source version, canonical reconstruction and individual stored predictions. Interrupted runs can be repeated without replacing prior evidence. No schema migration is required. The [hypothetical option comparison](../apps/engine/monument/direction_scores.py) uses the shared European pricer outside all order and account services.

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

## Reproduce the isolated native test split

Windows Application Control can prevent the native economy and C++ pricing tests from starting. Record any original failure first. Leave system policy intact. The following separate check uses an existing Ubuntu 24.04 WSL environment with x86-64 Python 3.12. The [verification helper](../research/validation/verify_native_linux.py) copies the tested sources into a temporary folder, checks Linux package versions against the engine lock and retains input hashes and JUnit XML. This verifies those five tests on Linux only.

From the checkout root in PowerShell, create a fresh output folder and prepare the pinned Linux wheels there. Internet access is needed for a cold wheel cache.

```powershell
$py = (Resolve-Path apps/engine/.venv/Scripts/python.exe).Path
$out = 'outputs/verification/native-' + [guid]::NewGuid().ToString('N')
New-Item -ItemType Directory -Path $out | Out-Null
Get-Content apps/engine/requirements.lock.txt | Where-Object {$_ -match '^(ziglang|pypdf|PyYAML|Pygments|annotated-doc|annotated-types|anyio|certifi|click|fastapi|h11|httpcore|httpx|idna|iniconfig|numpy|packaging|pandas|pluggy|pydantic|pydantic_core|pytest|python-dateutil|six|starlette|typing-inspection|typing_extensions|tzdata)==' } | Set-Content -LiteralPath "$out/native-linux.txt" -Encoding ascii
& $py -m pip install --disable-pip-version-check --no-compile --no-deps --only-binary=:all: --platform manylinux_2_28_x86_64 --platform manylinux_2_27_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 --platform manylinux_2_12_x86_64 --platform manylinux2010_x86_64 --target "$out/linux" -r "$out/native-linux.txt" *> "$out/linux-deps.log"
if ($LASTEXITCODE -ne 0) { throw 'Check linux-deps.log' }
wsl.exe --distribution Ubuntu-24.04 --exec python3 research/validation/verify_native_linux.py "$out/linux" "$out/linux-check"
if ($LASTEXITCODE -ne 0) { throw 'Check the Linux verification result' }
```

For a separate Windows regression after the original failure, explicitly select all remaining cases in an isolated R1 profile.

```powershell
$xml = Join-Path (Resolve-Path $out) 'portable.xml'
Push-Location apps/engine
try {
  $cases = & $py -c "import runpy; print(' '.join('--deselect='+case for case in runpy.run_path('../../research/validation/verify_native_linux.py')['TESTS']))"
  if ($LASTEXITCODE -ne 0) { throw 'Cannot identify the native split' }
  $opts = @('-m','pytest','--tb=short',"--junitxml=$xml") + $cases.Split(' ')
  & $py @opts
  if ($LASTEXITCODE -ne 0) { throw 'Check the Windows verification result' }
} finally { Pop-Location }
```

Keep both reports. A passing split run leaves the native Windows failure open.

### Additional ARIMA checks on Linux

If the Windows regression reports an Application Control error while importing the statsmodels simulation smoother, retain the Windows traceback and XML. The same helper can run just the two forecasting tests against a fresh copy of the unmodified sources in Ubuntu. Use the pinned base directory from the preceding procedure and new output paths. The extra packages include those required to load the research service and verify its dependency versions. They are confined to the verification folder. This check gives no assurance that ARIMA works in the Windows app.

```powershell
$pins=Get-Content apps/engine/requirements.lock.txt | Where-Object {$_ -match '^(patsy|scipy|statsmodels|requests|charset-normalizer|urllib3|threadpoolctl|optuna|alembic|colorlog|sqlalchemy|mako|markupsafe|greenlet|tqdm)=='}
$pins | Set-Content "$out/linux-models.txt" -Encoding ascii
& $py -m pip --isolated --disable-pip-version-check install --target "$out/linux-models" --no-compile --no-deps --only-binary=:all: --platform manylinux_2_28_x86_64 --platform manylinux_2_27_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --abi cp312 --report "$out/wheels.json" -r "$out/linux-models.txt" *> "$out/wheels.log"
if ($LASTEXITCODE -ne 0) { throw 'Check wheels.log' }
$pins=Get-Content apps/engine/requirements.lock.txt | Where-Object {$_ -match '^(hmmlearn|scikit-learn|cvxpy|clarabel|joblib|cffi|pycparser)=='}
$pins | Set-Content "$out/linux-extra.txt" -Encoding ascii
& $py -m pip --isolated --disable-pip-version-check install --target "$out/linux-extra" --no-compile --no-deps --only-binary=:all: --platform manylinux_2_35_x86_64 --platform manylinux_2_34_x86_64 --platform manylinux_2_31_x86_64 --platform manylinux_2_28_x86_64 --platform manylinux_2_27_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --abi cp312 --report "$out/extra-wheels.json" -r "$out/linux-extra.txt" *> "$out/extra-wheels.log"
if ($LASTEXITCODE -ne 0) { throw 'Check extra-wheels.log' }
wsl.exe --distribution Ubuntu-24.04 --exec python3 research/validation/verify_native_linux.py "$out/linux" "$out/arima-check" --arima-only --extra "$out/linux-models" --extra "$out/linux-extra"
if ($LASTEXITCODE -ne 0) { throw 'Check ARIMA verification' }
```

Compare the case names in `arima-check/native.xml` with the Windows failures. Count each test once across environments. The command leaves the original Windows reports and installed Python packages unchanged.

## Synthetic cash decisions

See [Daily persistence mechanism](../research/validation/nse-persistence/README.md) for the registered rule, causal clocks, account conventions, reconstruction commands and remaining gates. In Research evidence, use Momentum decision replay to inspect a frozen synthetic excerpt. It has no connection to activation. The normal paper service now completes all opening fills for a timestamp before settling any receipts that arrive during that bar.

## Built HTTP entry for desktop integration

[Production build preview and checks](monument-chain.md#local-preview-of-the-production-build) run the Sites output with the existing private gateway. Use an isolated preview when testing the built chain without development tooling in the serving process. This increment has no installed-profile selection or live trading permission.

Monument's [capture log](monument-chain.md#capture-stream-and-offline-log) uses an origin-bound subscription, WebSocket acknowledgements and an offline replay command. The gateway relays just that upgrade to the engine process it owns. A separate session journal and transactional checkpoint in the evidence registry track connections without advancing the worker's schedule. Preserve the entire profile when rolling back. The export reader requires the matching source version. The read-only HTTP monitor remains available to diagnostic clients.

The [engine bridge](../apps/gateway/engine.mjs) passes explicit runtime and profile settings to the private engine, sets its own callback and token, and disables Python user-site imports. The normal launcher also preserves the named settings for the existing Python data adapters, local models, GPU interpreter, paper images and outbound networking. The synthetic preview omits those extra settings. FYERS and Alpaca credentials stay outside both Python launch modes. This boundary covers environment inheritance at startup. It provides no isolation from files or other resources available to the same Windows user.

The [NSE report timeline](monument-chain.md#dated-instrument-ids-and-report-exports) binds the original coverage release to aggregates computed in order of actual receipt. The private [resolver](../apps/engine/data/nse_identities.py) needs the exact report, eligible session and matching ID. The public local route returns aggregate records only. Preserve the original parser, identity reader and both packaged JSON files for replay. Changing any of them requires a separately verified release and a matching browser digest.

## Monument desktop replay checkpoint · 20 December 2026

[Linked-chart decision replay](monument-chain.md#ce--pe-decision-replay) shares the synthetic chart with Momentum and Spot forecast. The engine owns quote reconstruction, six stress cases, abstention and quote-side outcomes. The gateway exposes only local metadata requests and ID-bound reads. Chart state restores one study at a time. The [desktop procedure](../apps/desktop/README.md) covers the separate review, four variance presets, two entry orders and thirteen download routes. The launch script uses the first Node executable on PATH. Verification requires Node 24 or later locally and major 24 on GitHub Actions. The [integration inventory](monument-branch-integration.md) tracks outstanding incoming work. Live execution remains disabled.
