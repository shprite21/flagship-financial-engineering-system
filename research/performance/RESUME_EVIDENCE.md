# FES research evidence for applications

Each statement describes a completed experiment. Historical comparisons use previously inspected data. No live or broker performance is claimed.

- Built a rolling comparison of eight portfolio tail models on 1,508 matched US equity sessions. Filtered historical simulation reduced 99% VaR breaches from 38 to 17 against Gaussian Monte Carlo. At 95%, the paired joint VaR/ES score difference was −0.275 with a multiplicity-adjusted block interval of [−0.824, −0.022]. [Results](results/risk-v1/results.json) · [Model](../../apps/engine/qresearch/tail_forecasts.py)
- Evaluated six market-making hedge policies on 11,520 synthetic policy paths across five scenarios. On 256 paired GBM seeds, targeting the edge of a cost-sensitive band reduced average hedge costs 13.1% versus the fixed threshold. Both policies lost money on average. [Paired results](results/stress-v1/results.json) · [Simulator](../../apps/engine/qresearch/option_simulation.py)
- Validated Black–Scholes prices and five Greeks against a separately compiled C++ implementation on 5,000 shared cases, including limiting values, with maximum absolute discrepancy below 2.3 × 10⁻¹³. [Numerical results](results/pricing-v1/results.json)
- Tested a forward-filtered HMM with whole-share accounting over 1,255 historical sessions. Moving from daily to 21-session decisions reduced annual turnover from 25.99× to 8.06× equity. The HMM did not outperform the static control at a matched 5% volatility target. [Controls](results/controls-v1/results.json)
- Conducted nested spread discovery across six peer groups. None of 360 pair-by-fold tests cleared the combined dependent false-discovery and stability screen. [Diagnostics](results/diagnostics-v1/results.json)
- Compared ten allocation methods across three estimation windows and five execution costs using 1,800 recorded fits. Equal weighting remained competitive on the six-stock survivor panel. [Portfolio results](results/portfolio-v1/results.json)
- Reproduced 42,460 BTC forecasts and audited feature timing. Expanded sentiment increased price MAE at all five Ridge horizons, and none of 414 raw posts had timely first-seen evidence. [Timing protocol](results/sentiment-v1/protocol.json) · [Matched results](results/sentiment-v1/results.json)

[Methods and limitations](REPORT-v1.md) · [Independent verification](verify_results.py)
