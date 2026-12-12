# FES remaining implementation prompt

Use the following as the next Codex objective. The [December 12 review](goal-checkpoint-2026-12-12.md) records the starting evidence.

## Objective

Continue implementing the Flagship Financial Engineering System in the existing checkout at `C:\quant\financial engineering terminal`. Deliver the full [33-section directive](unified-implementation-prompt.md), including its 18 engineering targets, 25-step acceptance workflow, phases 0–13 and reporting obligations. This continuation preserves the original requirements. The next operational milestone is **one approved daily NSE cash strategy making automatic, auditable simulated decisions on actual provider observations**. Real-money trading stays disabled.

Read `AGENTS.md`, [implementation](implementation.md), [master vision](MASTER_VISION.md), [learning boundary](learning-workstation.md), [roadmap](engine-roadmap.md), [implementation brief](engine-implementation-brief.md), the checkpoint review and the methodology for the subsystem being changed. Inspect Git status, source, registered studies, current test reports and available provider capabilities. Start from the existing research branch or its merged successor. Preserve unrelated changes, original projects, rejected trials, ledgers and private inputs. Reuse the Python engines, event store, gateway and React terminal. Keep the Sites manifest and Vite plugin.

## First deliverable — eligible evidence from source to decision

The NSE inspector now compares five dated cash files and shows the retrospective bonus disclosures at six cutoffs. Use the existing [bonus evidence](../research/validation/nse-paper-reference/bonus.json). The 2022 listing date is known, while the 2025 listing date and both account credit dates remain unverified. Keep the historical display separate from the sellable inventory calculation.

The [identifier audit](nse-session-audit.md#identifier-changes-between-the-two-snapshots) now establishes both ex-dates. Carry the separate reported and trading ISINs into the as-of instrument service. Test the September 13 discrepancy, prevent double adjustment and establish actual bonus credit and tradability dates before changing executable units.

1. **Establish coverage before evaluating a strategy.** Extend the [NSE audit](nse-session-audit.md) beyond its last verified session. Use authoritative exchange calendars, clearing and settlement, persistent instrument IDs, symbol and ISIN history, effective and first-known times, raw and adjusted units, dividends, splits, suspensions, exits and unvalued proceeds. Resolve the two changed ISIN histories with dated evidence. Cover the full causal warmup and next eligible session. Check provider OHLCV against archived official closes, retain disagreements and surface gaps and integrity grades in the terminal. Prevent retrospective corrections from entering earlier decisions. A missing value, stale heartbeat, missing event, revision or failed comparison must never silently become a price or a passed check.
2. **Establish an independently testable candidate.** Preserve the [rejected 63-session NSE strategy](nse-momentum-reference.md), the two-signal drawdown failure and all previously revealed periods. Before inspecting new outcomes, version a genuinely distinct economic hypothesis, candidate family, selection rule, validation windows, baseline, fees, stress tests, acceptance thresholds, failure treatment and evidence of prior sample exposure. Hold the other three components fixed when demonstrating a change to signal, sizing, execution or risk. Record every attempted variant. Use new evidence for confirmatory testing. Do not relax a failed gate or rebrand an exposed holdout as unseen.
3. **Implement and verify the four-component contract end to end.** Use Research projects → Strategy Survival → immutable strategy freeze → internal paper. Prefer 10–20 explicitly selected liquid NSE equities, daily time-series momentum, inverse volatility, ₹100,000 virtual capital, whole shares, long-only cash, no leverage and the next eligible open. Record deviations and the reason. Keep independent risk limits, data hashes, source versions, model parameters and approval identity. Check chronological signals and order projections against an independent calculation on identical prefixes. Reconcile costs, cash, holdings, partial fills, settlement, corporate actions and terminal marks. Distinguish historical fractional accounting from whole-share execution.
4. **Prove the publisher and runner.** Follow [the setup contract](paper-trading.md). Check backend entitlement and credential presence without exposing secrets. Verify authentication, coverage, first receipt, expiry, retry, disconnection and restart. Run the publisher separately from the browser. Activate only an eligible frozen version with the required authorization and a current validated feed. Collect actual first receipts, automatic decisions and simulated executions when the signal and cash permit. Cash is a legitimate outcome. Test a triggered fill separately with labeled fixtures when necessary. Close the browser, restart the service, prove no duplicate orders, reconcile the hash chain and export the complete historical and prospective evidence together. A downloaded historical bar cannot establish a prior prospective decision.
5. **Handle missing prerequisites explicitly.** If no candidate qualifies, retain its rejection. If provider access or market sessions are unavailable, record exactly which steps remain unverified. Continue independent work on dated data, release tests, control logic and offline replay. Never introduce fake connectivity, substitute a mock for external acceptance, force a trade, disclose a credential or change an archived run.

## Finish the remaining program

- **Integrity and research.** Apply dataset identity, data rights, as-of coverage, benchmark selection, bias warnings and code lineage to every registered run. Extend the current survivorship and integrity checks with negative controls, independently verified delisted histories, versioned corrections and complete exclusion logs. Demonstrate five reproducible end-to-end strategies, with policy comparisons, gross and net attribution, uncertainty, realistic capacity, validation and explicit promotion decisions. Preserve the existing four-policy historical comparison, HMM scores and SEC profitability findings. Add a preregistered ragged-edge macro nowcast with first and revised releases, two horizons per origin, naïve baselines, paired uncertainty and revision attribution.
- **Execution and portfolio operations.** Complete durable order states, duplicate prevention, uncertain acknowledgements, partial fills, cancel and restart reconciliation, stale-feed handling, aggregate limits, emergency controls, overlapping holdings and strategy attribution. Compare matched target weights, portfolio risk, modeled shortfall, expected results and observed outcomes. Keep direct research, project-linked, funded, manual and broker-paper evidence distinct. Evaluate authentic 30, 60 and 90-session records only as they accrue. Preserve the ability to inspect older ledgers without granting them unsupported attribution.
- **Broker and personal accounts.** Keep Alpaca’s current connection read-only until dedicated paper-only routing, explicit account selection and approval, official endpoint restrictions, idempotency, lifecycle reconciliation and strategy-linked receipts are implemented and tested. Never send a real-money order. Keep private Groww data separate. Reconcile one complete interval against independent beginning and ending balances and holdings, with daily P&L attributable to the minor currency unit. Report unexplained residuals and missing statements without inventing observations.
- **Terminal and learning.** Integrate the remaining section 23 screens as each owning capability becomes functional. Show source, time basis, currency, coverage, execution mode, limits, failed gates and recovery. Test desktop and phone, retry, reload and export. Preserve portfolio chart prominence, distinct series colors and signed P&L conventions. Finish one concept at a time from prerequisites and derivation through experiment, independent check, application and assessment. Require two actual dated, unassisted answers and a reassessment at least 14 days later for the stated learning goal. Record assistance and platform maturity separately.
- **Advanced work and independent review.** Complete remaining derivatives, fixed income, stochastic modeling, factor, intraday and statistical-arbitrage work under the data and accounting conditions of sections 16–20. Verify coupon dates, accrual, clean and dirty prices, quote repricing and DV01 under three bump sizes. Reproduce a frozen strategy and an independent pricing or curve convergence study in a clean environment with a counterexample for each. Keep optional agent work subordinate to deterministic infrastructure and explicit permissions.

## Verification and handoff

Run these from the repository root in PowerShell after setup. Keep the gateway and development server isolated from private state during automated tests. Use the documented fixture builders for browser tests. Review each exit code before accepting a stage.

```powershell
Push-Location apps/engine
$env:CVXPY_DEFAULT_CANON_BACKEND = 'SCIPY'
& ./.venv/Scripts/python.exe -m pytest
Pop-Location
Push-Location apps/gateway/tests
node --test
Pop-Location
Push-Location apps/web
node --test tests/quant.test.mjs
Push-Location tests
node --test
Pop-Location
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vinext/dist/cli.js build
Pop-Location
```

Resolve or isolate native and statsmodels failures in a supported environment while preserving Windows security controls. Measure branch coverage again on designated critical paths, targeting at least 90%. Verify all core public API schemas, authorization and failure behavior. Run independent numerical and temporal checks, fresh-process replay, benchmark the seven categories in section 28 and record hardware, versions, workload, method, tolerances and timing distributions. Test the actual user workflow and preserve the evidence for failures as well as successes.

Start the local terminal with `./start-flagship.ps1`. Keep the 18-target scorecard and 25-step operational ledger current with direct evidence, exact setup and reproduction instructions, date, source identity, test scope, failed checks, limits and unresolved dependencies. Follow all 20 reporting items in section 32 for completed phases. Verify each of the 33 sections against the current checkout before claiming completion. Report actual operational acceptance, research findings and learner evidence separately.
