# Reproducing the v1 experiments

Run from the FES root in PowerShell using the engine environment. [Registry](registry.json) records package versions, file digests, current Git parent, dirty-tree status and the publication checkpoint. It does not imply every run was made on that commit. Individual source fingerprints and the frozen original remain separate. Preserve line endings when checking byte hashes. The registry includes local-only outputs, including detailed positions and fills. Do not distribute prices, text, private archives, raw logs or fills without applicable rights.

## Verify before generating anything

```powershell
$python = 'apps/engine/.venv/Scripts/python.exe'
$lab = 'research/performance'
& $python "$lab/verify_results.py" --private
& $python "$lab/freeze_candidates.py" --verify
```

The first command recomputes returns, Sharpe, CAGR, turnover, exposure-episode reconciliation, VaR breaches, joint scores, BTC loss metrics and paired synthetic results independently of engine code. It checks archive hashes and every registered trial in the local SQLite store. Omit `--private` to skip private SQL and archive checks. Use `--metrics-only` for derived ledger verification alone. The second command needs the original inactive draft and checks the frozen snapshot. Do not run the registration script again.

## Replay to fresh directories

Use the private inputs below or byte-identical copies. All historical runners refuse an unexpected panel or depend on the registered inputs. Keep the original results folders. A fresh replay directory prevents modifying them.

```powershell
$prices = 'C:/quant/paper/data/processed/adj_close.csv'
$manifest = 'C:/quant/paper/data/manifest.json'
$btc = 'C:/quant/projects/X Sentiment Price Prediction agent/reports/recent_x'
$out = ".data/performance-check-$([guid]::NewGuid())"
& $python "$lab/run_spreads.py" --prices $prices --output "$out/spreads-v3"
& $python "$lab/run_exposure_checks.py" --prices $prices --output "$out/exposures-v1"
& $python "$lab/run_regime.py" --prices $prices --manifest $manifest --output "$out/regime-v1"
& $python "$lab/run_controls.py" --prices $prices --manifest $manifest --output "$out/controls-v1"
& $python "$lab/run_hedging.py" --output "$out/hedging-v1"
& $python "$lab/run_stress.py" --output "$out/stress-v1"
& $python "$lab/verify_pricing.py" --output "$out/pricing-v1"
& $python "$lab/run_risk.py" --prices $prices --output "$out/risk-v1"
& $python "$lab/run_risk_extensions.py" --prices $prices --output "$out/risk-extensions-v2"
& $python "$lab/run_score_sensitivity.py" --output "$out/score-sensitivity-v1"
& $python "$lab/run_portfolios.py" --prices $prices --output "$out/portfolio-v1"
& $python "$lab/run_diagnostics.py" --prices $prices --output "$out/diagnostics-v1"
& $python "$lab/run_sentiment.py" --source $btc --output "$out/sentiment-v1"
& $python "$lab/run_forecast_controls.py" --source $btc --output "$out/forecast-controls-v1"
```

Companion diagnostics read the saved v1/v3 panels under `research/performance/results` for matched comparison. The stress runner reads the saved hedging trials, forecast controls read saved BTC origins, exposure checks read original entry choices and allocation paths, and interval sensitivity uses the original forecasts. To audit a full replacement set, use an isolated copy of this directory and point its results directory at the fresh set. Do not retune after replay. CPU-only execution is sufficient. The pricing check requires Linux g++ or WSL with g++. The Windows native executable remains subject to Application Control. [Original baseline commands](AUDIT.md) use separate output locations.

The original X experiment can be replayed offline from its repository with its original dependencies using `python scripts/replay_models.py reports/recent_x`. The local launcher referenced a removed interpreter. The successful replay loaded its existing package directory with the compatible FES interpreter. Newer scikit-learn predictions differed, so the mixed-environment attempt was discarded. The FES retrospective runners use the recorded FES environment.

## Tests and evidence publication

From `apps/engine`, the regression command is shown below. The test client needs local loopback.

```powershell
$env:CVXPY_DEFAULT_CANON_BACKEND = 'SCIPY'
.venv/Scripts/python.exe -m pytest --tb=short -ra --disable-warnings
```

From `apps/web`, use the installed Playwright package or set `Q_PLAYWRIGHT_MODULE` to its module directory. The browser verifier launches a private loopback gateway and headless Edge with market requests disabled.

```powershell
node --test tests/quant.test.mjs
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vinext/dist/cli.js build
node scripts/verify-performance.mjs
```

From the FES root, `& $python "$lab/build_dashboard.py"` generates the static Evidence summary. `& $python "$lab/publish_results.py"` regenerates the local figures and registry and appends content-addressed study and trial objects to the private evidence store. It does not contact a remote service. Regeneration updates the publication checkpoint. Verify the original before doing so. No command in these instructions enables a broker, collects posts or submits an order.
