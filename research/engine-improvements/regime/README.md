# Fixed-fill sleeve netting audit

The published three-state HMM gave −0.14 net annual Sharpe versus −0.50 for static equal budgets (1,255 sessions; 2 bps commission and 3 bps slippage one way, 3% annual borrow; paired 97.5% interval −0.15 to +0.86). HMM total return was −4.16%. It traded 25.99× annualized notional. The sleeve-level simulator explicitly does not net equal and opposite legs for execution costs or borrowing.

This candidate asks a narrower question: what modeled friction would the **same already accepted**, same-date whole-share decisions incur inside a single account? It reconstructs the original ledger, sums signed contemporaneous deltas for each asset, charges the same execution rate on the external imbalance, and charges borrow on the aggregate previous-close short position. No rebalance changes, new fills or reinvestment. Accepted order size and close mark are inherited from the original FES simulator. A rejected order remains rejected. No crossover between dates or assets. The resulting counterfactual reconciles to the original NAV plus cumulative modeled cost savings; this is not a claim about an executable fill or about trading alpha. A broker may apply different short, settlement, collateral and order rules.

## Run

From the repository root:

    python -B research/engine-improvements/regime/netting.py --archive-only
    python -B -m unittest discover -s research/engine-improvements/regime -v

The archive command recomputes both prior performance records. It refuses to infer sleeve offsets from aggregate daily costs. The tests verify an independent toy ledger, malformed inputs, date causality and the actual engine account contract when its dependencies are installed.

Optional later-window study, using local, independently authorized data only:

    python -B research/engine-improvements/regime/netting.py --panel /path/panel.csv --manifest /path/panel-manifest.json

CSV columns: date (canonical ISO), KO, XOM, JPM, MSFT, JNJ, WMT. Include at least the preceding 504 sessions of common formation coverage and all 229 sessions from 2026-01-02 through 2026-11-30 (the [NYSE published holiday calendar](https://www.nyse.com/trade/hours-calendars)). The manifest includes sha256 of the exact CSV, captured_at (timezone-aware ISO timestamp), currency USD, price_basis adjusted-close, exchange_calendar XNYS, source, and sessions (all CSV dates in order from an independently generated source receipt). The code checks the later window's exact planned dates and an exact match to the caller's session receipt for the full input. The receipt is an input attestation, not proof of temporal data rights or prior exposure.

The study reruns the unchanged HMM and static baseline with the published settings and then evaluates the fixed-fill counterfactual on the HMM. No tuning on the 2021–2025 reference; the later period is predetermined here and must not be cherry-picked or called a blind holdout if previously inspected. Use the pinned engine dependencies. The report gives total return, Sharpe, drawdown, fees, slippage and borrow, and paired 20-session circular-block 97.5% intervals for Sharpe improvement and later-window netted Sharpe and return. These intervals condition on the realized input and inherited fills. A positive point estimate whose interval crosses zero is not evidence of a proven edge.

**Evidence currently unavailable:** the public 2021–2025 daily ledger records per-day aggregate turnover and charges, not same-asset signed sleeve quantities. Its private adjusted-close panel and source manifest aren't included. No independently authorized later prices and source receipt were available for this work. The candidate's OOS performance and any positive-net target remain unverified. This change does not enable trading.
