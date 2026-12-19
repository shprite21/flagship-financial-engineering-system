# Monument synthetic Trade Hunt evidence

Run this offline from a **frozen** Candidate Rank issue. It joins independent CE and PE activity rules to the existing quote/premium and rank evidence without creating a trading signal. No market data, historical option volume, live routes, account access or orders are used. No report can be promoted to trading; all outputs show `NO SIGNAL`, `execution: disabled` and a no-trade state.

Volume is a **separately generated, explicitly fictional cumulative counter**, not extracted from synthetic 15-second chart marks. The fixed burst occurs at the 179th ten-second endpoint. Counter differences use same-contract, same-session, same-version endpoints, no forward fill. Each endpoint has a ten-second receipt window; an observation later than its own deadline cannot repair the window or its use as the next opening reference. The most recent published window is therefore one clock interval behind the issue. `expected` is the raw arithmetic mean of only the preceding configured windows (8 by default); warm-up, a missing/late endpoint, a reset or zero baseline withhold RVOL. Footprints and signed flow cannot be inferred from this fixture.

The premium comparison uses the previous and current **15-second** same-contract synthetic two-sided quote midpoints, not a made-up 10-second tape. A prior or current rejected quote withholds the move. The separately labeled delta-adjusted residual subtracts prior theoretical delta times the observed fictional spot change; it is not signed trade volume. The spread limit uses the actual reported tick convention. CE and PE `min_rvol`, `min_increment`, `max_spread_ticks`, and optional `min_premium_move` can be specified independently. There is no estimated market threshold or live confidence.

`ACTIVITY_ONLY` passes the chosen offline activity/liquidity rules but has no passing original economic rank. `RESEARCH_CANDIDATE` also passes that already-frozen hypothetical rank. `BELOW_THRESHOLDS` retains failed rules; `INSUFFICIENT_EVIDENCE` identifies the unavailable check. The materialized report does not change or re-rank original candidates. Repeat at successive frozen ranks to watch incoming synthetic states; this is a bounded research scan, not a continuous market service. Non-synthetic Trade Hunt, quote rights, actual depth and signed flow, market calibration and live integration remain unverified.

```sh
# Run from apps/engine with the normal locked engine environment.
python -m monument.trade_hunt scan --rank frozen.json --tape tape.json --companion companion.json --output hunt.json
python -m monument.trade_hunt verify --rank frozen.json --tape tape.json --companion companion.json --report hunt.json
```

An optional synthetic settings JSON can select `pattern: burst|missing|late|reset|zero_history`, `history_windows: 2..12`, or separate `ce` and `pe` rule objects. Verification takes embedded settings from a report but regenerates its full canonical bytes from verified upstream files. The prerecorded outcome review is rejected as a scan input.
