# Cost-aware synthetic options market making

**Outcome: the frozen candidate earned positive cash P&L in both matched holdout families, but failed the adverse regime. Do not promote it to a strategy or interpret the result as a live edge.** All files are a separate research experiment. Existing engine results, broker controls, order paths, and UI are unchanged.

The [legacy replay](legacy.json) reproduces the published 64 pairs, 780 events each. No hedge: mean terminal **marked** P&L −$1,458 and delta RMSE 482.57 shares; original next-event hedge: −$2,836 and 219.99 shares, including $509 hedge fees and $1,017 adverse slippage per path. Those positions stayed open. The marked baselines are not numerically comparable to the cash-based results below.

## Protocol

- The original customer simulator draws side conditional on observed fair value and prior quote midpoint, then sends the reported side at the dealer's own price; widening both sides can raise simulated spread capture without deterring customers. The primary replay uses one common per-event draw for arrival, side, bounded reservation offset, and quantity. The latter still has the legacy shifted Poisson size up to 25; arrival still uses 62%, and the side equation retains the legacy value/direction terms. The same latent draws are used in the controls and candidate. A buy crosses only if the posted ask is at most current fair plus its offset; a sell requires the reverse against the bid. The offset is uniformly $0.02–$0.16 per option unit in the matched case. This is a synthetic, favorable-to-intermediation demand assumption, not an estimate from market fills.
- Use the actual FES account and analytic pricing functions with the original 780 events, $100,000 initial cash, 100 multiplier, margins, price tick, stock/option fees, stock slippage, and spot/strike $100. Run fixed quotes without hedging, fixed quotes with the legacy 15-share next-event hedge, and one inventory- and cost-aware quote policy on the same realized spot path. The candidate has no access to current or future customer draws or future prices. Quote and hedge instructions are made at the available event and may execute on the next event only; simulated stock hedge processes first. To reflect bounded displayed liquidity, the candidate never offers more than three contracts per side and sizes against an ex-ante share-equivalent delta cap; it can still quote to reduce existing risk if the cap is exceeded. No new positions are carried past the scoring period.
- Optimize only on 24 development seeds. Four predeclared combinations pair a half-spread floor of one or 1.5 estimated one-event premium moves (plus contemporaneous option-fee and estimated hedge friction) with share hedge triggers 60/90 and corresponding residual targets 25/40. Choose the greatest mean liquidated cash P&L among candidates that meet risk and activity limits. The [freeze](freeze.json) chose width 1.5, trigger 90, residual target 40. Each candidate leans its quote with inventory; the maximum lean is 45% of its half-width. There was no holdout selection.
- At the last event close options at the rounded synthetic external bid/ask (half-width maximum of $0.03 and 0.25% of fair, bid floored at zero), and stock across the same costed hedge basis. Both include fees. This assumes sufficient terminal liquidity and a net cash package close, not independently time-prioritized market fills. Zero terminal bid means the option receives no recovery. P&L is closed cash less starting cash; this is not expiry settlement.
- For each primary family and stress, require positive lower 95% confidence bound both for cash P&L and for paired cash improvement against **both** controls. Separately require mean path delta RMSE ≤220 shares, 95th-percentile path delta RMSE ≤300 shares, worst ceiling(5%) path mean loss ≤$3,000, and no post-close account defaults. Minimum activity is mean ≥100 traded option contracts and at least 20 in each path. A candidate cannot pass by remaining idle. Confidence intervals are 5,000 percentile bootstrap resamples of independent whole paths (paired for comparisons), pointwise; not market confidence or multiplicity-adjusted. Stress sensitivity uses the same 96 holdout seeds pooled and is not an additional independent sample.

## Frozen findings

Numbers round to nearest dollar; P&L is the mean after fees, adverse hedge slippage and synthetic close-out in all arms. Dollar costs and residual risk remain separate gates. Full source-linked results and per-group paired intervals are in [validation.json](validation.json).

| Regime | Paths | Fixed unhedged | Fixed hedged | Candidate cash P&L (95% CI) | Candidate delta RMSE | All gates |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Matched A | 48 | −$7,272 | −$8,559 | $1,734 ($1,475 to $1,982) | 72.0 | Pass |
| Matched B | 48 | −$7,587 | −$8,590 | $1,641 ($1,430 to $1,856) | 72.6 | Pass |
| Triple stock hedge cost and slippage | 96 | −$7,430 | −$10,928 | $1,279 ($1,114 to $1,455) | 72.3 | Pass |
| Half customer willingness | 96 | −$8,476 | −$9,522 | $102 ($15 to $192) | 61.3 | Pass |
| Faster and more adverse flow, 1.6× realized volatility, 4.5% jump | 96 | −$16,084 | −$17,457 | −$1,346 (−$1,633 to −$1,073) | 75.1 | **Fail** |
| Optimistic sensitivity (not a gate) | 96 | −$3,937 | −$4,608 | $4,476 ($4,298 to $4,657) | 79.1 | Not used |

The toxic fast case breaches the tail-loss limit ($4,159 worst 5% mean) despite low average residual delta. Quoting from a fixed model volatility, the maker trades stale prices against participants that can wait to cross a mispriced quote. A delta filter is not protection against selection, jump, or liquidity risk. The thin-budget result leaves little room for unmodeled costs. There is no queue, competitor book, market impact, adverse-side option exit liquidity validation, borrow, financing or real option feed. No forward execution readiness is claimed.

## Run

From the repo root, using a Python with NumPy and Pydantic:

```bash
python -B -m unittest discover -s research/engine-improvements/market-making -v
python -B research/engine-improvements/market-making/study.py legacy
python -B research/engine-improvements/market-making/study.py develop > freeze.json
python -B research/engine-improvements/market-making/study.py validate --freeze freeze.json
```

The checked-in freeze belongs to Python 3.12.16 / NumPy 2.3.5. To verify those *same frozen parameters*, without rerunning development selection, in the repository-locked environment or another compatible runtime:

```bash
python -B research/engine-improvements/market-making/replay_compat.py research/engine-improvements/market-making/freeze.json
```

The rebind checks the original digest, retains source and evaluation gates, and records both runtimes. This is an evaluation compatibility test, not a new holdout or a change in candidate. A hash establishes byte consistency, not trusted study authorship.
