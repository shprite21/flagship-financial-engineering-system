# FES progress review · 12 December 2026

**The historical macro milestone is complete for its registered sample. The first provider-backed paper deployment is still open.** The terminal can now show which decision was eligible before a simulated fill and reconcile the resulting positions. No eligible candidate or authenticated prospective feed was demonstrated. The default paper store had zero deployments at this review.

[Remaining-work prompt](remaining-work-prompt.md) · [Full 33-section specification](unified-implementation-prompt.md) · [Roadmap](engine-roadmap.md)

## How much is complete?

| Measure | Supported by the evidence | Remaining |
|---|---|---|
| [Section 28 engineering targets](unified-implementation-prompt.md#28-testing-and-quantitative-acceptance-criteria) | **8 of 18** meet the stated target in the tested scope (44%) | **9 partial, 1 unmet** (56% open) |
| [Section 29 first deployment](unified-implementation-prompt.md#29-mandatory-end-to-end-acceptance-workflow) | **10 of 25** steps demonstrated on historical observations (40%) | **15 open** (60%). No actual prospective observations or fills |
| [90-day historical comparison](dated-allocation.md) | **24 of 24** policy, window and cost combinations retained | Broader generalization and prospective confirmation |

These are counts of acceptance criteria. They have unequal effort and dependencies, so they cannot determine the percentage of engineering hours left. Partial work receives no completion credit. A valid negative research finding counts as an evaluated hypothesis. It cannot authorize deployment.

### Engineering scorecard

| # | Target | Status | Evidence and boundary |
|---|---|---|---|
| 1 | Four configurable components | Partial | [Historical catalogue trials](single-strategy-lifecycle.md#comparing-implementation-files) retain four configuration and four implementation hashes. One seeded strategy passed four isolated settings changes and a signal implementation change. Broader model coverage and independent numerical checks for the other implementations remain open. |
| 2 | Data identity and integrity | Partial | [Dated events and grades](dated-allocation.md) cover selected workflows. Historical security changes, delistings and per-run grading remain incomplete. |
| 3 | Temporal correctness | Met | [Timing tests](../apps/engine/tests/test_market_panel.py) and [dated decisions](../apps/engine/tests/test_dated_allocation.py) passed their publication, revision, future-perturbation and execution checks. This covers the designated fixtures. |
| 4 | Three universe methods | Met | [Survivorship lab](dated-allocation.md) compares eligible, final-survivor and final-index portfolios on shared draws for 2,000 synthetic securities. |
| 5 | Seeded replay | Met | [Seed and replay checks](../apps/engine/tests/test_dated_allocation.py) and [risk replay](../research/validation/nse-momentum/risk.json) establish reproducibility on the reference cases. |
| 6 | Vectorized and event-driven paths | Met | [Research pipeline](../apps/engine/research/pipeline.py) and [event ledger](../apps/engine/paper/service.py) execute under separate fill conventions. |
| 7 | Compatible decision parity | Met | [Archived comparison](../research/validation/nse-momentum/parity.json) matched 8,620 weights and 1,724 order projections. The current [sleeve test](../apps/engine/tests/test_paper_research_sleeves.py) checks activation through next-open fills. Actual forward parity remains open. |
| 8 | Gross and net results | Partial | [Research results](../apps/engine/research/workspace.py) and [paper costs](paper-trading.md) exist. Coverage and independent reconciliation across applicable engines remain open. |
| 9 | 10,000 risk paths | Met | [Two exposures](../research/validation/nse-momentum/risk.json), 20-session horizon, independent tail ordering and replay. The calibration is a fixed ten-name sample. |
| 10 | Five robustness methods | Met | [Survival](../apps/engine/research/survival/methods.py) includes chronological splits, rolling tests, parameter sensitivity, cost stress, execution stress and block bootstrap. The [reference assessment](../research/validation/nse-momentum/result.json) retained warnings and unavailable layers. |
| 11 | Five complete strategies | Partial | Multiple studies exist. Five comparable strategy packages with independently reproduced full lifecycles are unverified. |
| 12 | One actual prospective strategy | Unmet | [NSE reference](nse-momentum-reference.md) failed its mandate. The publisher has fixture evidence only. |
| 13 | Critical branch coverage | Partial | [Earlier measurement](../research/validation/dated-allocation/verification.json) covered 686 of 722 exits in 13 files. Changed modules require new measurements on the release revision. |
| 14 | All core API schemas | Partial | Typed requests and authorization tests cover important routes. A complete endpoint inventory with negative contract tests remains open. |
| 15 | Lineage for every run | Partial | [Projects](single-strategy-lifecycle.md) retain frozen trials and prior holdout exposure. Coverage across registries and legacy results remains unproven. |
| 16 | Integrated frontend | Partial | [Learning](learning-workstation.md), research and [deployment checks](evidence/paper-comparison/checks.json) work. Unified integrity, order reconciliation and operational monitoring remain open. |
| 17 | Full methodology and operations documentation | Partial | [Architecture and methods](implementation.md) exist. Cross-engine coverage, troubleshooting and the final phase reports remain incomplete. |
| 18 | Real-money orders disabled | Met | The [paper service](../apps/engine/paper/service.py) simulates locally. The [Alpaca gateway](../apps/gateway/alpaca-paper.mjs) permits read-only requests. Gateway tests passed. |

## Evidence that changes the next decision

- **Historical macro.** Two Dow energy securities, 44 decisions, three disjoint 2020 windows, four policies and ordinary and doubled costs. The combined rule gained an estimated 9.56 bp per day relative to static allocation at ordinary costs. The paired 95% interval of −7.50 to +27.72 bp crosses zero. Keep the [result](dated-allocation.md) as inconclusive. The [1,255-session HMM](macro-regime-validation.md) and [six-company profitability study](published-profitability.md) also failed to establish their intended advantages.
- **Point-in-time coverage.** Four [Nifty roster checks](../research/validation/nifty-membership/result.json) matched all 50 ISINs each. The [NSE audit](nse-session-audit.md) matched 3,850 fields in 770 bars across 70 sessions through December 11. Both reports came from NSE. Two ISINs changed since formation. Coverage between snapshots and independently observed FYERS receipts remain open.
- **First deployment.** [Steps 3–12](nse-momentum-reference.md#operational-acceptance) used the documented historical alternative. The ten-stock reference returned +11.44% against +11.19% on the reserved segment, but returned −6.97% at triple costs on development. The rejection stands. Steps 1–2 require entitled authentication. Steps 13–16 need a qualifying version and a prospective publisher. Steps 17–25 require real receipts, decisions, accounting, restart, comparison and combined export. Historical archives and fixture accounts cannot close those steps.
- **This checkpoint.** In Deployments, choose **Compare positions**. An artificial 50% target produced 10 held shares after a partial fill. Their closing weight was 10.89%, a gap of −39.11 percentage points. Only one of three marks had an eligible prior target. The inspector recovered from an interrupted request and a reload. A separate historical draft restored ₹65,000 and ₹35,000, then failed readiness on an 18.0% drawdown against a 15% limit. [Desktop](evidence/paper-comparison/comparison-1440.png) · [Phone](evidence/paper-comparison/comparison-390.png) · [Sleeves](evidence/paper-comparison/sleeves-390.png) · [Recorded checks](evidence/paper-comparison/checks.json)

## Remaining scope by phase

**Identifier audit follow-up.** Four circulars and five cash files now establish both ex-dates and a one-session discrepancy between the reported and trading identifiers. A separate download matched all nine hashes. The [audit](nse-session-audit.md#identifier-changes-between-the-two-snapshots) leaves the eligibility and completion counts unchanged. Historical bonus availability and integration with executable units remain open.

| Phase | Delivered | Next proof needed |
|---|---|---|
| 0 · Audit | [45 areas](engine-capabilities.md), [44 projects](engine-catalogue.md), [ATH public repository review](engine-references.md) | Refresh the dated assessment against the final release. |
| 1–2 · Data and paper | FYERS archive and publisher contracts, simulator, cost and restart tests | Authenticated observations and an eligible candidate through all 25 steps. |
| 3–5 · Integrity, models and validation | Dated membership, vintages, shared decisions, replay, held-out study | Complete identifier and action histories, comparable model versions and five reproducible strategies. |
| 6–7 · Portfolios and broker paper | Separate funded accounts, weight comparison, read-only broker connection | Aggregate limits and attribution, durable broker-paper lifecycle, receipt reconciliation and recovery. |
| 8–9 · Macro and terminal | Historical comparator, forecast scoring, research and learning views | Mixed-frequency release forecasts, broader dated coverage and connected operational screens. |
| 10–11 · Finance and learning | Pricing, curve, risk and forecast experiments, dated practice | Independent convergence and counterexamples, instrument lifecycle accounting, actual submissions and delayed reassessment. |
| 12 · Optional agents | Architectural comparison | Defer until deterministic workflows pass. Keep privileges bounded. |
| 13 · Independent validation | Focused tests, multiple replay and benchmark records | Clean full-suite results, fresh coverage, operational and security review, reproducibility handoff. |

The 30-day source objective has bounded historical evidence. The 90-day comparator ran on the documented sample. Six-month [personal reconciliation](personal-portfolio.md) and learning evidence remain open. The twelve-month clean replication, counterexamples and independent valuation work also remain open. No mastery or personal portfolio accuracy is inferred from software tests.

## December 14 handoff

New historical catalogue trials record [source files for each stage](single-strategy-lifecycle.md#comparing-implementation-files). In a temporary checkout, reversing the momentum signal changed only its stage fingerprint, the overall source hash, targets and net returns on fixed synthetic prices. Shared files changed the expected groups. Project comparison can show changed files across builds while keeping incompatible performance overlays disabled. Legacy records retain their original evidence.

The focused run passed 60 engine tests. Three additional tests rejected repacked exports with altered code or inconsistent component records after recalculating the outer checksums. The test client emitted one deprecation warning. All 36 focused web tests, TypeScript and the production build passed. The browser comparison, freeze and reload ran on a synthetic project. Replaying its downloaded ZIP verified two development trials, one reserved-period result and one Survival run. This adds no prospective observations. The scorecard is unchanged.

## December 13 handoff

The [daily feed routing exercise](paper-trading.md#routing-separate-daily-schedules) used the gateway and terminal with separate artificial stock and ETF accounts. The accounts showed different closes, survived engine restart and rejected mixed coverage. A stock publication rollback left the ETF feed available. This verifies routing mechanics only. The default single-feed configuration remains available. No user provider configuration was changed.

The [auction schedule correction](nse-session-audit.md#when-the-closing-auction-started) removes a five-minute error from 44 pre-rollout sessions. The 135-session replay reproduced its December summary. Ten stocks had futures in all 21 August reports. Direct security-master evidence remains unavailable. Both publisher schedules retained the prior feed on failed batches and clock reversals in separate fixture directories. Checks passed for 109 Python tests with one deprecation warning, 35 web tests, TypeScript, production build and desktop and mobile browser workflows. Prospective acceptance is unchanged.

The [publisher replay](nse-session-audit.md#separate-stock-and-etf-publisher-checks) now verifies separate stock and ETF baselines across all 135 sessions. Both rejected five invalid inputs. The inspector exposes both windows, report receipts, historical decisions and scheduled settlement. Edge checks passed at 1440 and 390 pixels, along with 46 focused Python tests, 35 web tests, TypeScript and production build. These are historical checks with no new prospective observations.

The [135-session extension](nse-session-audit.md#research-adapter-warmup) adds 65 earlier sessions and brings the two-format comparison to 7,425 fields. In an isolated historical replay the research adapter blocked 125 bars and accepted 126, then produced nine decisions and 14 simulated fills. A fresh process resumed pending orders. Independent daily balances agreed within half a paisa. The original 70-session replay also passed. The focused run passed 92 Python tests with one test-client deprecation warning, 35 web tests, TypeScript and the production build. No prospective observations were added.

The [dated NSE ledger exercise](nse-session-audit.md#historical-ledger-stress-test) verified 19 capped allocations, a future-price perturbation, a fresh-process restart with pending orders, seven simulated fills and settlement. The initial reference erroneously counted a 16:00 payout at an earlier close. The corrected reference and ledger agree through December 11. SQLite connections now close after either commit or rollback. The rerun passed 91 focused Python tests with one test-client deprecation warning, 35 web tests, TypeScript and the production build. These test counts overlap earlier runs. The exercise used a frozen allocation on historical reports and did not advance prospective acceptance.

The [independent reversal check](../apps/engine/tests/test_paper_research_sleeves.py) matched research and paper targets across five successive synthetic closes for each of two sizing methods. It reopened the service with pending orders and followed whole shares through purchase, sale and settlement. A full sale left a residual basis of about 4.55 × 10⁻¹³ in one case. The ledger now retires the exact remaining cost. The first settlement run passed 82 of 84 tests. Both new cases lacked the calendar session after the last decision. Adding that session without exposing its prices allowed all 60 paper tests, including both cases, to pass on rerun. The 35 web tests, type check and production build passed. No authenticated feed or live orders were involved. The acceptance counts above are unchanged.

The [research-to-paper checks](paper-trading.md#research-version-checks) verified two synthetic trends in combined and funded accounts through the next opening. Changed settings and source versions were rejected. The runner preserved the last processed bar when the source changed. A focused rerun passed 124 engine tests and 35 web tests, TypeScript and production build. The engine emitted one test-client deprecation warning. These totals overlap earlier runs. This evidence does not change the prospective acceptance counts.

Edge verified the comparison at 1600, 900 and 390 pixels and retained all four versions through freeze and reload. The synthetic project exported its evidence and flagged 180 previously exposed sessions after recapture. Survival reported 1 pass, 14 warnings and 3 unavailable layers, with zero prospective observations. The workflow passed its mechanical checks. No candidate earned investment approval. The production build and TypeScript checks passed.

The [component experiment](../apps/engine/tests/test_component_versions.py) used one seeded time-series momentum baseline and four variants. Only the intended stage fingerprint changed in each variant. Changing commission from 2 to 20 basis points preserved every target and all 179 weekly reset weights. Weights drifted apart between resets as fees changed NAV. A shared asset cap changed both sizing and risk. This checks historical mechanics only. The 44 focused engine tests and 35 web comparison and quantitative tests passed. The local engine source also included unrelated work in progress, so a clean checkout should regenerate its own fingerprints.

The extended release reproduced byte for byte from the local cache. Eight reference tests passed, including rejection of changed source hashes, sizes, URLs, overlaps and omissions. The replay rejected a one-paise change to the ETF close. The web quant tests, TypeScript check, production build and Edge checks at 1440 and 390 pixels passed. The full engine suite was not repeated. No FYERS credentials were present in the shell. The operational and engineering counts remain unchanged.

## Verification on December 12

The [December 11 extension](nse-session-audit.md#replay-the-december-11-extension) adds four sessions and twelve public exchange archives. The resulting 70-session sample has 770 bars and 3,850 matched fields across two NSE formats. The terminal exposes the full schedule. Seven reference tests, 16 web quant tests, TypeScript, production build and Edge checks at 1440 and 390 pixels passed. No provider observations or deployment steps were credited.

The [portfolio replay](nse-session-audit.md#portfolio-baselines) expanded the five transition sessions to 55 instrument observations and 275 fields including the ETF. Across a separate 66-session sample, all 3,630 fields matched the NSE press reports. The 106 focused engine tests included a simulated two-change chain and unchanged security. All 16 web quant tests, TypeScript and the production build passed. Continuous history and provider confirmation remain open.

The [dated NSE baseline](nse-session-audit.md#enforce-the-baseline-during-publication) reads both cash-file formats across the two identifier changes. It extracted 25 official fields. The publisher and archive comparison passed a simulated transition, including rejection of double adjustments. The existing 66-session replay still matched 3,630 fields and rejected a one-paise change. The local evidence registry held zero FYERS history archives. The two new windows therefore have no provider comparison.

The [identifier lookup](nse-session-audit.md#identifier-changes-between-the-two-snapshots) now covers five observed sessions for two securities. Six reference tests passed, including receipt boundaries, data conflicts and unsupported dates. The terminal displayed all three evidence settings at 1440 and 390 pixels. The 16 quant tests, TypeScript and production build passed again. The remaining gap is continuous dated coverage and integration with the provider and execution workflows.

The follow-up credit reconciliation run passed 91 focused Python tests, including the earlier 89. One simulated entitlement of 360 units was released in two increments of 100 and 260 across a restart. In a separate funded test, crediting 17 units to one sleeve left 28 locked there and all 45 locked in the other sleeve. The publisher rejected backdating across a missed open and the prior publication. Edge repeated the locked inventory checks at both widths. No external receipt was authenticated.

The latest [paper ledger](paper-trading.md) check covered two simulated split and bonus combinations. Value and total basis survived the unit changes. Liquidation sold only available shares and waited for a matching release. A separate restart case showed 474 total units including 360 locked after a subsequent purchase. Edge confirmed both quantities at 1440 and 390 pixels. The focused rerun passed 89 Python tests, 16 web quant tests, TypeScript and the production build. These counts overlap the earlier checks below. The [NSE audit](nse-session-audit.md) does not establish either account credit date. This work leaves the acceptance counts unchanged.

The checkpoint ran 187 focused Python tests with zero failures or skips, 72 web tests including all 16 quant tests, all 41 gateway tests, TypeScript checking and the production build. Browser verification used isolated local stores at 1440 and 390 pixels. The engine issued a FastAPI test-client deprecation warning. The earlier full engine report recorded 641 of 649 passing, with five native checks and three statsmodels-dependent checks failing under Windows application controls. This checkpoint did not rerun the entire Python suite. Local reports are retained in `outputs/verification/goal-review.xml` and `outputs/verification/nse-paper-reference/engine-junit.xml`.

The current shell exposed neither FYERS credential variable nor either Alpaca paper credential variable. No broker call, provider login or account activation was used to establish operational acceptance. The new fingerprint check protects attribution to a historical experiment. Older paper records without an independently matching source and dataset remain inspectable as separate ledgers.
