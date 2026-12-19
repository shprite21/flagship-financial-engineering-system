# Daily persistence mechanism

The [registered rule](protocol.json) fixes the universe and assumptions in advance. The engine currently accepts an artificial tape for this replay. No official exchange sessions, authenticated history, investment performance, strategy approval or deployment follow from the example. The fictional dates even include weekends. The ten labels illustrate the fixed roster without implying historical membership on the displayed dates.

In FES Research open **Research evidence → Momentum decision replay → Inspect synthetic decisions**. Each of twelve checkpoints has the same ten instruments in each cost case. Compare session 170 to 171 for ADANIPORTS.NS. A request for 60 shares yields a simulated opening fill of 15 due to participation. Compare ASIANPAINT.NS on 188 and 189 to see the bonus lock. Switch to triple costs to see how integer holdings and fees depend on costs despite identical targets. **Download both excerpts** saves the exact verified JSON. A missing or altered file withholds both cases and offers a retry. This read-only viewer has no deployment action.

## Timing and accounting

- [PersistentBlocks](../../../apps/engine/strategies/momentum/persistence.py) observes the seven endpoints from t−147 to t−21. It compares endpoints directly so a flat block or total never counts as positive. Four strictly positive blocks and a strictly positive total are required. The last 21 sessions are skipped for the signal only.
- [Sizing](../../../apps/engine/portfolio/persistence.py) uses 63 daily simple returns through t with sample standard deviation. Exclude zero volatility, normalize eligible inverses once, cap each at 20% and retain cash. [Risk](../../../apps/engine/risk/persistence.py) uses 21 prior base portfolio returns through t−1, each earned on the previous base weights. The annualizer is √252. Scale by the smaller of one and 10% divided by annual volatility. Use a zero cash-market exposure target until estimable or if volatility is zero. Missing required bars invalidate the tape before simulation.
- Session numbers start at one. The first base weights are at 148. Base returns for 149–169 first inform close 170. A first whole-share fill is possible at open 171. The last close has no next opening on the tape. A drawdown of 15% or worse pauses new decisions for the remainder of this exercise. There is no automatic restart.
- The [pipeline](../../../apps/engine/research/persistence.py) reuses the fractional close-to-close backtester with one-row lag and drift. The [paper adapter](../../../apps/engine/paper/persistence.py) uses the same targets, raw next opens, previous volume, sells first, alphabetical buys, settled cash, outstanding reservations, opening risk checks and whole shares. Daily orders expire after that opening attempt. Commission is 10 bp of slipped notional and directional slippage is 5 bp. Stress triples both. Corporate actions are predetermined at the opening. Only split and bonus units adjust the price series going forward. The account separately accrues and receives cash income. Its sale proceeds settle before the second following artificial session. A bonus grant stays locked without credit evidence.
- In grouped [paper accounting](../../../apps/engine/paper/accounting.py), each symbol can use cash available by the open. The caller now settles intrabar receipts once all symbols have processed their opening. This also applies to the [existing service](../../../apps/engine/paper/service.py). See the midday payment and opening gap regression in [test_paper_trading.py](../../../apps/engine/tests/test_paper_trading.py).

## Independent reconstruction

From the repository root in PowerShell with the pinned Python 3.12 environment, create a fresh local registry. This can run offline. There is no way to supply another data feed or executable archive to this command.

```powershell
$py = (Resolve-Path 'apps/engine/.venv/Scripts/python.exe').Path
$script = 'research/validation/nse-persistence/run.py'
$out = Join-Path 'outputs/verification' ('persistence-' + [guid]::NewGuid().ToString('N'))
$registry = Join-Path $out 'evidence'
$record = & $py $script --root $registry --synthetic --export "$out/first.json"
if ($LASTEXITCODE -ne 0) { throw 'Recording failed' }
$key = ($record | ConvertFrom-Json).run_id
& $py $script --root $registry --verify $key --export "$out/second.json"
if ($LASTEXITCODE -ne 0) { throw 'Replay failed' }
if ((Get-FileHash "$out/first.json").Hash -ne (Get-FileHash "$out/second.json").Hash) { throw 'Excerpt changed' }
Push-Location apps/engine
try {
  & $py -m pytest tests/test_persistence.py tests/test_paper_trading.py --tb=short
  if ($LASTEXITCODE -ne 0) { throw 'Mechanism check failed' }
  & $py -m pytest ../../research/validation/nse-persistence/test_replay.py --tb=short -p no:cacheprovider
  if ($LASTEXITCODE -ne 0) { throw 'Identity check failed' }
} finally { Pop-Location }
```

[run.py](run.py) verifies both protocol hashes and the exact ordered formation list. The registry stores the source archive, study source bytes, complete raw fixture, stage settings, per-session features, proxy, account, controls and excerpt identity. Verification compares current code, rebuilt input and all outputs with the registered objects. It refuses source drift. Reverification of a past record requires a separately reviewed matching checkout and environment. The viewer pins the exact previously verified synthetic excerpt by SHA-256. New experiments never overwrite that file.

[control.py](control.py) implements independent scalar block, volatility, cap, risk, turnover, fee and drift calculations. It reconstructs balances, valuation, positions, basis, entitlements and realized results from the event stream with independent synthetic event clocks. It checks recorded fills against eligibility, time, side, volume and order constraints. It does not independently generate the entire order stream. Absolute tolerances are 1e−10 for rates and 1e−7 INR for money. The early-clock, prefix, price and action perturbation, low-volume and risk-exit tests are in [test_persistence.py](../../../apps/engine/tests/test_persistence.py).

A new cohort study still requires rights, dated security identities, contemporaneous receipts, coverage, a reconciled benchmark, matched historical reconstruction, validation and approval. Earlier observations are exposed. The 630 prospective sessions and sealed last 126 remain unobserved in this study. The procedure above consumes no holdout.
