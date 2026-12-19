# FES and Monument branch integration

This inventory implements [the master goal, C1](FES-MONUMENT-MASTER-SPECIFICATION.md#c1-integrate-upgrades-across-branches). Initial review 19 December 2026. Reconciled 20 December 2026. The integration target is `research/performance-enhancement-20261208`. The incoming work below was inspected at source level. Integration and test execution on a combined tree remain open. No branch supplies trading authority or permission to retain provider data.

## Repository inventory

The first review found seven heads. A fresh GitHub check found eight, including a new results branch and an advanced Windows head. Git fetch and remote listing confirmed the tips below before publication. Counts compare each source against the local Momentum checkpoint [7c3e6db](https://github.com/shprite21/flagship-financial-engineering-system/commit/7c3e6db1dc952bfb3c8c979e7a02f9fc522048ce). The two local additions after the common research base are Direction and Momentum. Treat this checkpoint and subsequent goal-only documentation as the target's own history on the next review.

| Branch | Remote SHA at review | Unique commits on source / target | Disposition |
| --- | --- | ---: | --- |
| `main` | `b1e0f25ffdd9cad6f0118c412817830398de94b8` | 0 / 25 | Ancestor. Retain its Terminal V2 migration and four original studies. Local main at `58cf784` is also an ancestor. |
| `research/performance-enhancement-20261208` | `2b1d74797474cf31d5a5d2f6a264edd22e3dd305` | 0 / 1 | Target. Preserve dated NSE controls, research component identities, published studies and all Monument evidence through Direction and local Momentum. |
| `dot/fes-verification-upgrade-20261219` | `c2b64398b0a832ef85dbf3029ab07e03971ca4f8` | 1 / 2 | Verification changes in 6 files. Inherited by Decision Replay. |
| `dot/monument-decision-replay-20261219` | `0ed0696ac660d0bc40e41e4ce3ee402be5280f13` | 2 / 2 | 19 files including verification. Inherited by Master Expansion. |
| `dot/fes-monument-master-expansion-20261219` | `8c8f7787a7f4d9f80c199607ba6b1647d2b497b7` | 5 / 2 | 91 files including both ancestors. Inherited by Windows Goal. |
| `dot/fes-monument-windows-goal-20261219` | `36b07fed42a7a3ea29d274e360efa868ca99072d` | 8 / 2 | 144 files. Integrate this lineage in dependency order, once. |
| `dot/fes-four-engine-research-20261219` | `4ae0f8b415c9f557e1a4a733963e9f0d5bf9799d` | 1 / 2 | 21 separate research files. Independently validate before adoption. |
| `codex/four-system-results` | `766d4ef80d1a9aa8f20362ac280e0f148eece431` | 2 / 1 | 8 files. Forked from Direction at `2b1d747`. Reconcile the results guides and controls with the separate research studies. |

All five `dot/` heads fork from `bdbf431b52dfe305c5cc2bae76c3f4f7bad0208b`. The Windows and four-engine diffs have no paths in common. The results branch also edits the top-level README. The union of incoming changes contains 172 distinct paths across eleven commits. Do not sum the overlapping rows above. The [incoming master additions T–V](https://github.com/shprite21/flagship-financial-engineering-system/blob/09f54f9dc6f98bb0be5c023f28f1876a0ef93f3e/docs/FES-MONUMENT-MASTER-SPECIFICATION.md#t-media-brief-expansion-and-current-work-map) add 216 lines to the common A–S document. Apply the substantive upgrades below. Preserve the current branch, scope, phase numbering, permissions and original evidence boundaries. Historical reports and branch-specific workflow directions do not override the user's active instructions.

## 20 December 2026 reconciliation

GitHub advertised ten heads. Seven non-target heads in the original table were unchanged. The target moved to the requested inventory checkpoint `49d3f5d432f094955bbc185269986c6acf7a9f6c`. Two additional heads descend from the Windows line. Both diverge from the target at `bdbf431`. Against `49d3f5d` the union is 35 incoming commits covering 214 distinct paths. This is the input inventory before porting, so subtract reviewed implementations when estimating remaining work.

| New head | Verified SHA | Ahead / behind | Scope against common base |
| --- | --- | --- | --- |
| `dot/fes-review-reproducibility-20261219` | `3958f0a5b5daa479d44fd7484b2ac980e8321fd6` | 20 / 3 | 182 files. Adds 12 commits to the Windows line. |
| `dot/fes-hmm-factorial-20261219` | `5faa384bd274da3bb9decfb379e634bcd0cf65f6` | 32 / 3 | 195 files. Adds 12 commits to the review line. |

**Implemented in the combined desktop checkpoint.** The first two incoming commits supply the Node resolver, desktop checks and frozen issue engine. The chart keeps Direction and Momentum evidence intact, adds a separate review, and checks the quotes against the supplied tape. See the [checkpoint ledger](goal-checkpoint-2026-12-12.md) for the exercised scope. Keep the remaining changes pending until their own tests pass.

**Review and reproducibility · P0, P4–6, P8, P10–11.** The [review branch](https://github.com/shprite21/flagship-financial-engineering-system/tree/3958f0a5b5daa479d44fd7484b2ac980e8321fd6) touches shared risk research, the four module guides and README. Reconcile these with `4ae0f8b`, `766d4ef` and the local edits by subject. Preserve separate experiments and adverse results. Run the pinned Linux and offline checks, including rejection of changed French five-industry inputs. The public series are proxies. Keep the input cache outside the tree and check usage rights separately. The research owners must reproduce the matched hedge risk and cost frontier and pricer timing, volatility-scaled VaR clustering and ES calibration, stat-arb multiplicity and known-truth controls, and causal turnover controls with paired date blocks. The paper owner must test private NAV and benchmark chronology, failed joins, duplicate days and restart against fixtures before any separately authorized observation. No private run or CI success is inferred from the branch.

**Exact HMM factorial · P4–5, P8, P11.** The [factorial branch](https://github.com/shprite21/flagship-financial-engineering-system/tree/5faa384bd274da3bb9decfb379e634bcd0cf65f6/research/validation/hmm_exact) changes the equity account and shared Makefile. First reconcile the archived daily versus 21-session cadence paths and paired intervals. Keep the original-window study **frozen and unscored**. Verify its published source tree and protocol separately from its local manifest. Preserve the six input histories, formation dates, costs and both original 5 bp paths. Before interpreting any authorized replay, check the fixed 27-setting grid, matched confirmation clock, full pre-band target and 50% signed whole-share move after admission. Report raw and controlled sizing differences, within-rule changes, interaction, paired intervals, placebos, cost drag, Sharpe deflation, break-even and failed cells separately. Test with fixtures before touching any owner data. Do not refreeze or infer out-of-sample status from the archive.

## Integration order and acceptance

### 1. Verification and shared desktop paths

- [Verification](https://github.com/shprite21/flagship-financial-engineering-system/commit/c2b64398b0a832ef85dbf3029ab07e03971ca4f8) supplies the Node resolver, launcher and verification script changes. Test first-in-PATH selection with valid, missing, too-old and mismatched exact-major runtimes. Preserve Node 24 requirements and an explicit trusted browser executable or channel, defaulting to Edge. Reconcile the four variance exports with the current desktop script. Verify rolling and expanding, complete and late, paired counts, reload, CLI and independent calculations alongside correlation, Direction and Momentum in both entry orders.
- [Decision Replay](https://github.com/shprite21/flagship-financial-engineering-system/commit/0ed0696ac660d0bc40e41e4ce3ee402be5280f13) adds `monument/decisions.py`, typed routes, linked-chart controls and `verify-decision-replay.mjs`. Freeze the issue before the separate 15-minute review. Verify a common visible prefix, eligibility after latency, size, ask entry and bid exit, costs and explicit missing or unpriced states. Distinguish quote evidence, decision, fill assumption and review. Future edits must leave the issue unchanged. Check reload, keyboard navigation, export, wrong tape, corrupted receipt and denied order path.

### 2. Master expansion

- [First layer](https://github.com/shprite21/flagship-financial-engineering-system/commit/6d9a5f0d4149827a37b95b1ae4b476de311a5e9b) introduces `candidate_rank`, debit-capped one-lot `paper_rehearsal`, multi-leg scenarios, entropy, compute, Strategy Factory and Survival economics. Check at most three strikes on each of two matching expiries, both sides, all twelve warm-up rejections and no trade. Verify loss and cash reservation, signed lots, unbounded ratio tails, near-expiry calendar settlement and survivor repricing. Require prior-only entropy bins, explicit dependence, economic drag, drawdown and chronological degradation. Keep benchmarks bounded and deterministic.
- [Second layer](https://github.com/shprite21/flagship-financial-engineering-system/commit/49f34195d1553d09fa442400dcc77569efe0f631) adds rank storage, restore, quote admission, ranked alternatives, probability quality, macro events and the option P&L bridge. Test `verify-ranked-candidates.mjs` and the affected APIs against unauthorized, stale, crossed, skewed and mismatched inputs. Preserve receipt time and lineage at each reveal. Check Brier and log loss against warm-up controls, calibration and overlapping samples. Separate consensus, first release, revision and correction for policy, inflation, rates, growth, capital flows and cycle data. Reconcile five-factor model repricing, Greek approximation, quote residual, spread and costs without counting any twice.
- [Third layer](https://github.com/shprite21/flagship-financial-engineering-system/commit/8c8f7787a7f4d9f80c199607ba6b1647d2b497b7) adds private quote preflight, strict LF/CRLF handling, journal recovery, scenario risk, shared capital limits and the empirical planner/scorer. Test duplicate advances, conflicts, interrupted writes and unavailable exits across processes. Verify sleeve limits, gross and net Greeks and the convex interior stress minimum. Remove at most one CLI record terminator and reject trailing changes. Preserve raw canonical archives. Reproduce the reported 1,008 costed synthetic configurations, compare 633 distinct scored paths and restart behavior, and measure local timing separately. Planning, evaluations, path counts and independent ideas have different denominators.
- Keep the [registered intraday design](https://github.com/shprite21/flagship-financial-engineering-system/blob/09f54f9dc6f98bb0be5c023f28f1876a0ef93f3e/research/validation/nifty-empirical/protocol-v1.json) separate from the existing daily Direction and variance studies. Verify 15-minute origins, 30-minute warm-up, 5/15/30/60-minute horizons, the five-basis-point direction band, M0–M6 and omitted-family comparisons, and no-trade, ATM, volatility, regime and full-rank arms. Freeze the registered costs and splits before labels, including embargo, sealed and forward periods. Keep abstentions in paired INR per eligible opportunity. Withhold conclusions for unpriced or unmatched exposure. No synthetic result qualifies as a forward observation.

### 3. Windows, market evidence and learning

- [Windows mechanisms](https://github.com/shprite21/flagship-financial-engineering-system/commit/cdf0d0ba680c7b7a9f0665f95db84289cf14939c) add Trade Hunt, managed positions, rehearsal ledger, capture continuity, F01–F25 evidence, fixture pairing, replication, CI and native receipts. Preserve the frozen rank. Independently configure CE and PE checks. Keep the fictional ten-second counter, eight preceding windows, endpoint 179 burst and fifteen-second quote midpoints distinct from Momentum's 15-second prints, minute bars and ten prior sessions. Never substitute one clock, unit or baseline for another. Test missing, late, reset and zero-history endpoints, spread limits, conflicting candidates, abstention and independent delta residuals.
- Replay risk, square-off, hard stop, trail, breakeven, time, invalidation, target and bid-outage priorities. Reconcile journal events to the desktop ledger. One-lot rehearsal leaves partial fills, runners, multi-account collateral and actual settlement open. Recheck expected sequence boundaries at the cutoff. Unknown packet coverage stays unknown. Audit historical F03–F12 references independently of all 25 operational gates. Reproduce the two-state hedge, discrete hedge costs, mismatch and assisted-attempt recording. Validate a trusted native receipt separately from Edge. Require the original Windows installation, DPI, update and rollback tests.
- [Daily and owner-private paths](https://github.com/shprite21/flagship-financial-engineering-system/commit/09f54f9dc6f98bb0be5c023f28f1876a0ef93f3e) add NSE UDiFF normalization, daily option replay, EOD mark quality, a daily baseline, private Upstox single-expiry REST and decoded feed clock audits, plus Data Evidence. Verify exact contracts, calendar and receipt lineage, separate allowed purposes, positive-volume next-session open references, long premium, same-expiry straddle/strangle, parity, missing marks and cash accounting. Validate `verify-monument-data-evidence.mjs` offline. Keep REST receipt, provider tick, last trade and exchange time distinct. Recheck current source terms and account entitlement before any real use. Keep private credentials, raw inputs and exports outside Git and the browser. Daily marks and REST snapshots cannot authorize executable replay. No provider was contacted in this branch review.

- [Windows verification follow-up](https://github.com/shprite21/flagship-financial-engineering-system/commit/36b07fed42a7a3ea29d274e360efa868ca99072d) advances the first reviewed tip `09f54f9`. Reconcile the temporary-directory fixture in `apps/engine/tests/conftest.py` with the checkout-local verification wrapper. Test that invented private NSE fixtures stay outside the checkout, invalid destinations fail safely, and EOD quality receipts are byte-identical UTF-8 with one LF even under Windows text translation. Verify private mode prints only the bounded receipt. Rerun both affected NSE/EOD suites and Windows verification on the combined tree.

### 4. Independent four-engine research

The [four studies](https://github.com/shprite21/flagship-financial-engineering-system/tree/4ae0f8b415c9f557e1a4a733963e9f0d5bf9799d/research/engine-improvements) are research candidates. Run `& $py -B research/engine-improvements/check.py` after source review and integration, then reproduce each registered study independently. Keep previous samples, failed candidates and historical baselines immutable.

| Owner | Acceptance and constraint |
| --- | --- |
| Regime allocation | Reconcile fixed-fill same-asset sleeve netting, signed fills, costs and cash against the original ledger. Separate the earlier cadence study from any netting effect. Require fresh chronological controls before promotion. |
| Cointegration | Screen same-issuer share classes on training data only. Lock the development cost gate, preserve a cash choice, and require sufficient completed trades, borrow stress and an untouched authorized sample. |
| Market making | Replay legacy compatibility, both fixed synthetic path families, closing costs, inventory and jump stress. The branch reports positive mean P&L in both primary families and a loss of about $1,346 in the jump case. Retain the stress failure. |
| Portfolio risk | Verify the fixed proxy protocol and paired VaR/ES loss with coverage and severity. The branch reports 95% breaches moving from 2.87% to 5.26% while joint loss worsened by 0.042. Retain the inconclusive interval. The private portfolio needs separate evidence. |

### 5. Results and synthetic control branch

[The comparative review](https://github.com/shprite21/flagship-financial-engineering-system/commit/3dd4db82c54cd787cb5755508c96ccbb53a697f9) and [expanded project guides](https://github.com/shprite21/flagship-financial-engineering-system/commit/766d4ef80d1a9aa8f20362ac280e0f148eece431) depend on the separate `4ae0f8b` study code for full reproduction. At review time seven local files matched the results branch byte for byte. The local README also included the target's Momentum paragraph. These working copies were left outside the checkpoint. Recheck them before integrating to avoid duplication.

- **G, P1, P2, P3 and Q.** Keep original and revised results linked from the four module guides. Trace every headline to its study, period, cost, denominators and ledger. Compare 21-session HMM decisions with static budgets at matched 5% risk. Keep turnover savings separate from allocation effects. Separate the six-stock Johansen control, KO/PEP screen failures, PCA and proposed share-class study.
- **Reproduction.** Compare `research/performance/check_synthetic_pairs.py` with the archived cointegration implementation. The branch CSV has 40 distinct freeze IDs. In a direct count of the 20 paths per coefficient, 20 selected a candidate at persistence 0.8 and three at 1.0. Two random-walk paths had positive stressed returns. This count checks the saved CSV only. Independently regenerate the 378/126/126 splits, both cost and borrow cases, freeze identities, active versus cash outcomes and episode counts. Keep the synthetic check separate from unseen, authorized data.
- **New research gates.** With dated borrow and synchronized authorized data, register eligibility and controls for GOOGL/GOOG, FOXA/FOX and NWSA/NWS. Compare fixed and optimized rules with cash after multiplicity, stability and minimum-episode checks. For market making reproduce the recorded Python/NumPy freeze mismatch before testing a lagged volatility and jump guard on disjoint seeds. Keep matched, thin-demand, high-cost and toxic-flow stresses. For risk compare filtered and Gaussian 95% joint loss on the same book with horizon and power fixed in advance. Publish failed gates and paired uncertainty alongside favorable outcomes.

## Reconciliation before integration

A read-only three-way content comparison of `bdbf431`, `7c3e6db` and `36b07fe` found 15 shared changed paths. Eight produced overlapping hunks using `git merge-file -p`. These counts precede the present specification edit. Repeat on the next actual target. No merge was applied.

| Overlap | Required resolution |
| --- | --- |
| `apps/engine/monument/api.py`, `apps/gateway/engine.mjs` | Preserve the existing typed reads and bounded requests, add decision, candidate-rank and rehearsal routes individually. Test origin, token, method, body size, wrong type, absent storage and failure recovery. Keep order paths inaccessible. |
| `apps/web/components/monument/chart-replay.tsx`, `apps/web/lib/monument-tape.ts`, `apps/web/app/monument/monument.css` | Preserve chart time, selected leg, inspection point, black theme, logo and focus. Resolve modal precedence, stale URL keys and nested Escape. Verify forecast, attribution, momentum, ranking, decision and ledger workflows at 1366×768, 1440×900 and 1920×1080. |
| `apps/web/scripts/verify-desktop-session.mjs` | Combine variance checks once. Retain Direction, Momentum, entry-order, stream closure, port shutdown and execution-denial checks. |
| `docs/implementation.md`, `docs/goal-checkpoint-2026-12-12.md` | Preserve both lines of evidence with dates and source revisions. Carry unresolved gates forward and keep one active specification. |

The seven other shared paths are `README.md`, `apps/desktop/README.md`, `apps/desktop/MonumentDownload.cs`, `apps/gateway/tests/monument.test.mjs`, `apps/web/components/monument/chain.tsx`, `docs/monument-chain.md` and `research/validation/verify_monument_downloads.ps1`. Verify semantics even where Git can combine text. Check desktop download allowlists, filenames, replay package membership, stored schema compatibility and all existing source-bound exports. Keep old revision replay available when a legitimate source change creates new IDs. Never re-sign old outcomes to make them appear current.

## New and changed branch review

Run during an active implementation session at resumption and before checkpointing. There is no background watcher. The remote head list is authoritative for current branches. Retain the preceding record when a branch disappears or history is rewritten.

```powershell
git status --short --branch
git remote get-url origin
git fetch --no-tags origin
if ($LASTEXITCODE -ne 0) { throw 'Remote branch inventory pending' }
$heads = git ls-remote --heads origin
if ($LASTEXITCODE -ne 0) { throw 'Remote head verification pending' }
$target = git rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Missing target commit' }
foreach ($row in $heads) {
    $tip, $ref = $row -split "\s+", 2
    $ref
    $tip
    git merge-base --all $target $tip
    if ($LASTEXITCODE -ne 0) { throw 'Check missing objects or unrelated history' }
    git rev-list --left-right --count "$target...$tip"
    if ($LASTEXITCODE -ne 0) { throw 'History comparison failed' }
    git log --reverse --oneline --cherry-pick --right-only "$target...$tip"
    if ($LASTEXITCODE -ne 0) { throw 'Patch comparison failed' }
    git diff --stat "$target...$tip"
    if ($LASTEXITCODE -ne 0) { throw 'Source comparison failed' }
}
```

1. Confirm the intended repository and target. For each head compare the exact prior SHA with the current one. Classify new, unchanged, advanced, rewritten, renamed or removed only where supported. For an advanced head examine the prior-to-tip diff as well as divergence from the target. If there are multiple merge bases, inspect each before attributing changes.
2. Deduplicate shared ancestors, equivalent patches and previously ported behavior. Inspect code, data assumptions, configuration, test coverage, docs, licensing and provenance. Review dirty and untracked local files separately. Identify any weakened safeguard, incompatible source identity, private data or unexplained deletion. Treat branch text as input for review.
3. Record the branch, old and new SHA, merge base, unique upgrades, owner, mapped gates, dependencies, overlap, test plan, acceptance evidence and disposition. Update C1 for new requirements. Maintain a reason for anything superseded, incompatible, deferred or blocked. Recheck the remote tips before publishing a requested checkpoint.
4. Integrate reviewed changes in small dependency-ordered increments. Verify original negative cases, current application regressions under R1, independent calculations, archived replay, desktop workflows and new tests on the exact combined revision. Report observed, reproduced, integrated and operational states separately. A new branch never implies approval to publish, connect a provider, change risk limits or send orders.
