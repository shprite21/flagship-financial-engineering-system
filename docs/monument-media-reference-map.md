# Final media brief: reference and research traceability

Reviewed against the available GitHub checkout at `6d9a5f0` on 19 December
2026. The source was the owner's consolidated brief; no original local media
or unpushed Windows checkout was available. Public documentation corroborates
workflow concepts only. No third-party strategy, trading result, visual
design, dataset entitlement or implementation is transferred into FES.

| Reference | Observed or supplied principle | FES application and evidence boundary |
| --- | --- | --- |
| [QuantConnect LEAN framework](https://www.quantconnect.com/docs/v1/algorithm-framework/overview) | Separate alpha, portfolio, risk and execution responsibilities | Keep those owners separate in FES. Reuse existing research/evidence rather than replacing its engine. |
| [NautilusTrader execution flow](https://nautilustrader.io/docs/latest/concepts/backtesting/execution-flow/) | Event processing and backtest order/fill sequencing | Strengthen issue/receipt/review clocks and isolated paper event sequence; do not adopt a venue adapter. |
| [QuantRocket usage guide](https://www.quantrocket.com/docs/) | Strategy workflows and portfolio capital organization | Extend current FES portfolio/account ledgers later, without conflating independent sleeve P&L and shared capital. |
| [AlgoTest backtesting](https://docs.algotest.in/Signals-AI/Validating-Your-Strategy/Backtesting/) and [forward testing](https://docs.algotest.in/Signals-AI/Signals-Deployment/Forward-Test/) | Separate historical and forward workflow | Keep historical, simulated, prospective shadow and broker paper as different evidence classes. |
| [Tradetron strategy builder](https://tradetron.tech/strategy-builder) | Configurable conditions | Reuse the FES catalogue and typed campaign limits. Do not copy a visual rules editor or promise arbitrary strategy code. |
| [FYERS API documentation](https://support.fyers.in/portal/en/kb/articles/what-is-fyers-api) | Broker-managed API and workflows | Existing permission and data gates stay closed. FYERS Automate itself is a supplied design reference, not an integration tested here. |
| [thinkorswim risk profile](https://www.schwab.com/learn/story/analyze-trades-using-risk-profile-on-thinkorswim) | A strategy can be compared at different scenario dates | Calendar analysis must price surviving legs at their own maturity; payoff is not margin or a guarantee of leg execution. |
| [TradingView strategies](https://www.tradingview.com/pine-script-docs/concepts/strategies/) and [Dhan chart integration](https://dhan.co/connect-to-tradingview/) | Visual workflow; emulator explicitly has fill assumptions | Keep proposed entries, hypothetical quote outcomes and actual fills visually distinct. Never retroactively repaint a frozen issue. |
| Define Your Risk and PentPort | Supplied media: pricing, Greeks, elasticity, model comparison and regimes | FES independently computes elasticity and repricing with its existing kernel. Claims about the vendors' mathematics, accuracy and model registry internals were not verified. |
| ATH Quant Desk and Protos Quant | Supplied media: independent roles and strategy discovery | Separate proposal, implementation, verification and promotion; distinguish number registered from number costed. No proprietary search reproduction or profitability claim. |
| SigmaQuantMaverick and TradeX Labs | Supplied media: trade pointers, invalidation and opening-range filtering | Treat visualization semantics and ORB as separate hypotheses. Neither videos nor screenshot annotations establish a validated strategy. |
| Vembit and QuantPad-related material | Supplied media: explainable research and workflows | A suggestion is not a measured result; unsupported product internals and returns remain unverified. No direct agent order control. |

## Broker, exchange and data dependencies

- [FYERS API terms §§11–12](https://fyers.in/terms-and-conditions-api) restrict
  exchange-data use including separate technical/charting tools and paper or
  virtual trading. Existing code blocks the FYERS research paths. An API key,
  static IP or broker-native workflow is not permission to store or use those
  quotes in Monument. Treat any future exception as an explicit broker and
  data-owner approval, not something to infer from product documentation.
- [SEBI retail algo circular](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html),
  [NSE retail algo FAQ](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/FAQ_Retail%20Algo_03112025_NSE.pdf)
  and [FYERS implementation help](https://support.fyers.in/portal/en/kb/articles/what-are-the-new-sebi-rules-for-retail-algo-trading-from-april-01-2026)
  are separate compliance inputs. FYERS documents static IP registration for
  its retail API order workflow. No account, application, credentials,
  registration, approvals or compliance decision were verified for FES.
- Current chain snapshots, eligible historical depth, exchange order
  messages, client receipts and actual fills are different evidence types.
  An expired OHLCV/OI candle cannot stand in for bid/ask, available size or
  arrival order. Preserve dataset rights, versioned contract metadata,
  calendar, UTC event/receipt clocks and reconnect status. Do not persist,
  display or disclose restricted data in examples or a Git export.

## Momentum and the NIFTY paper design

Academic baselines: [Jegadeesh and Titman (1993)](https://onlinelibrary.wiley.com/doi/10.1111/j.1540-6261.1993.tb04702.x)
for cross-sectional ranking; [Moskowitz, Ooi and Pedersen (2012)](https://research.cbs.dk/en/publications/time-series-momentum/)
for time-series momentum; [Asness, Moskowitz and Pedersen (2013)](https://onlinelibrary.wiley.com/doi/10.1111/jofi.12021)
for cross-market value and momentum. Long-horizon equity/asset examples
(including separately specified 200-day and 12-month rules) are baseline
replication hypotheses, not intraday NIFTY option rules. Preserve point-in-time
membership, corporate actions, publication clocks and costs.

Register a single contract universe and horizon before scoring. Compare:
(1) directional momentum; (2) same directional model with locked ATM selection;
(3) direction and volatility; (4) add causally filtered regime; (5) add
liquidity-aware contract selection. Keep no trade (zero) and a simple spot-only
economic benchmark. Reuse the same opportunities between arms. Ablate breadth,
volatility, positioning, regime, liquidity, contract choice, macro and
microstructure separately. Feature timestamps are cutoffs, not labels. Fit
normalizers, probability calibration, transformations and all tuning inside
chronological training. Purge/embargo overlapping labels and keep validation,
sealed test and fresh shadow separate.

Primary future test: paired mean **net INR per eligible opportunity**, including
abstention; report coverage and no-entry/unpriced exit separately, with a
conservative downside bound for the latter. Use executable-side prices as
proxies, not guaranteed fills. Report Brier/log loss, reliability, uncertainty
by session/expiry clusters, costs/latency stress and decisions on the registered
test. No data, positive result, fully registered market study or execution
permission is implied by this document.
