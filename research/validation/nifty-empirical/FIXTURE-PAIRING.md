# Paired native Monument quote replay

Run from the repository root in the pinned engine environment:

    python -B research/validation/nifty-empirical/fixture_pairing.py > paired-fixture.json
    python -B research/validation/nifty-empirical/fixture_pairing.py --verify paired-fixture.json

The frozen diagnostic compares the built-in quote-scenario gate with the existing spot-drift rule and no trade. It uses all 21–44 minute origins, each 15 minutes ahead, on published fresh weekly and monthly ATM-pair fixtures in both latency modes. The spot-only rule and quote scenario gate use the same available one-lot option legs at each origin, with the same receipt timing, ask-to-bid accounting and flat illustrative fees. The adverse case adds one tick on each side. The declared design has no tunable inputs or holdout-based selection. Freeze all issues before running their reveals; replay every artifact and check each valued round trip with a separate Decimal calculation. Return explicit abstentions, nonfills, and unpriced exits on the same denominator; an unpriced outcome prevents a point estimate.

Comparisons across origins are counterfactual opportunity tests, not simultaneous positions in a capital account. The same underlying path is reused across expiry and latency variants, and most 15-minute windows overlap. The report gives the number of distinct spot paths, a disjoint-window count and no confidence interval or p-value. Pooled totals are mechanical illustrations, not an empirical average on independent cases.

The native fixture uses a 250 ms minimum delay and a 30-second window. The separate empirical protocol uses different lag, exit wait and dated costs. The report records how often any tape marks land in the shorter empirical windows; this is a schedule diagnostic, never proof of provider quote eligibility or fillability. The native fixture outcomes are not valid input for the empirical outcome scorer. Real-data gates, unknown venue fees, prospective receipts and trading permissions remain open.

Verification from `apps/engine`: `python -B -m unittest discover -s tests -p test_nifty_fixture_pairing.py -v`.
