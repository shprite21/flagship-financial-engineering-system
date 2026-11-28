# Treasury curve and option-pricing validation

The regular-coupon bootstrap repriced all 440 constructed par bonds across 22 December 2025 Treasury curves to within **2.23 × 10⁻¹⁶ per unit face**. Interpolating a missing published tenor was materially harder. Across 110 withheld quotations, the root-mean-square error was **3.66 basis points** and the largest absolute error was **10.50 bp**. These checks measure different properties: exact repricing verifies the algebra on its own inputs, while the held-out tenors measure interpolation error against independent observations on the same date. [Computation and input fingerprints](validation.json)

## From published par yields to discount factors

The source is the U.S. Treasury’s December 2025 daily par-yield XML feed. Its frozen bytes have SHA-256 `09f0a14a15295b1ff4f6e8cb17cefd4dc19d4113ffb68fb7de6eb9dae6871534`. The archive’s feed-update timestamp is **2026-11-27 01:03:22 UTC**. That timestamp identifies this retrospective copy. It does not establish what a market participant saw in December 2025. Treasury publishes constant-maturity par rates derived from market inputs and its own interpolation methodology. [Archived XML](inputs/treasury-202512.xml) · [Official monthly feed](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month=202512) · [Treasury methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)

The model uses seven published points from six months through ten years. On December 31 their annual par yields were 3.59%, 3.48%, 3.47%, 3.55%, 3.73%, 3.94% and 4.18% at maturities 0.5, 1, 2, 3, 5, 7 and 10 years. Linear interpolation of **par coupons** supplies the thirteen intermediate half-year grid points. No extrapolation is needed. Each grid point defines a hypothetical USD par instrument with unit face, fixed semiannual coupons, settlement on a coupon date and equal half-year accruals. These assumptions omit accrued interest, irregular periods, security-specific spreads, taxes, holidays and actual bond day counts.

For the instrument maturing in period $i$, let $c_i$ be its annual par coupon and $D_j$ the discount factor for payment $j$. With $D_0=1$ the par condition and recursion are

$$
1=(c_i/2)\sum_{j<i}D_j+(1+c_i/2)D_i,\qquad
D_i=\frac{1-(c_i/2)\sum_{j<i}D_j}{1+c_i/2}.
$$

Continuous zero rates are $z_i=-\log(D_i)/t_i$. Six-month forward rates are $-2\log(D_i/D_{i-1})$ and apply to the intervening half-year. For each date the validation runner independently solves the simultaneous lower-triangular cash-flow system $A D=\mathbf{1}$. The maximum absolute discount-factor discrepancy across the month was $4.44\times10^{-16}$. For each of the five interior published tenors, it also removes that tenor, interpolates its neighbors and compares the resulting par coupon with the removed quote. The 110 errors are cross-sectional reconstruction errors on historical dates. They provide no time-series forecast evidence.

![Published U.S. Treasury par yields, interpolated par coupons, bootstrapped zero rates and six-month forwards on December 31, 2025.](treasury-curve.png)

For the final date, a hypothetical ten-year 5% coupon bond costs **106.73047 per 100 face**. Its semiannually compounded nominal yield to maturity is **4.17000%**. With cash flows $C_i$, price $P=\sum C_iD_i$ and a parallel continuous-zero shock $h$, the stressed price is $P(h)=\sum C_iD_i e^{-h t_i}$. Differentiating gives duration $-P'(0)/P=8.03899$ years, convexity $P''(0)/P=73.92775$ years² and DV01 of **0.08580 per 100 face**. A +100 bp shock gives a directly repriced value of **98.53264**. Independent central differences with $h=10^{-5}$ agreed with analytical duration within $1.19\times10^{-8}$ years and convexity within $1.06\times10^{-6}$ years².

Nelson–Siegel uses a level, the loading $(1-e^{-t/\tau})/(t/\tau)$ and that loading minus $e^{-t/\tau}$. Svensson adds the curvature loading at a second decay. Conditional on positive decay parameters, least squares fits the linear coefficients to the twenty constructed zero rates. The respective in-sample errors were **1.02 bp** and **0.48 bp**. The extra curvature parameter improves this fit; its economic identification and out-of-date predictive value remain open. [Engine implementation](../../../apps/engine/qresearch/term_structure.py)

## European and American option methods

The saved example has spot and strike 100, maturity one year, volatility 20%, continuously compounded rate 5% and zero dividends. Under risk-neutral GBM, $S_T=S_0\exp[(r-\sigma^2/2)T+\sigma\sqrt{T}Z]$ for standard normal $Z$. Integrating the discounted put payoff over the profitable region gives **5.5735260223 per underlying unit**. Direct numerical quadrature and the engine’s closed-form BSM value agreed within $2.67\times10^{-15}$. The studies assume constant coefficients and frictionless pricing. [Analytic implementation](../../../apps/engine/qresearch/options.py) · [Numerical engines](../../../apps/engine/qresearch/option_methods.py)

For one binomial interval, $u=e^{\sigma\sqrt{\Delta t}}$, $d=1/u$ and $p=(e^{r\Delta t}-d)/(u-d)$. Backward induction discounts the expected next-node value. The trinomial implementation coalesces two half-steps and uses probabilities $(1-p)^2,2p(1-p),p^2$ calculated with the half-step probability. American valuation takes the maximum of immediate exercise and continuation at each grid exercise date. The implicit PDE uses backward Euler in time on a finite log-spot grid, a tridiagonal linear solve and discounted asymptotic boundary values. Spatial and temporal grids both refine as the plotted step count increases.

![Absolute pricing error for the European put at six grid resolutions compared with the analytic price.](option-convergence.png)

| Time steps | Binomial absolute error | Trinomial absolute error | Implicit PDE absolute error |
|---:|---:|---:|---:|
| 32 | 0.062238 | 0.031183 | 0.077804 |
| 128 | 0.015607 | 0.007808 | 0.010254 |
| 512 | 0.003905 | 0.001953 | 0.002003 |

The runner reproduces all three saved grids and recomputes three additional grids. At 512 steps the American put values are **6.088851** (binomial) and **6.088906** (trinomial). Their agreement is a discretization check for this payoff and grid. The two trees share a construction. The independent integral checks European pricing only. At the saved Monte Carlo seed, 8,192 evaluation pairs and a separate 1,024-pair pilot produced an antithetic price of 5.57507 (SE 0.05144) and a discounted-stock control-variate price of 5.59801 (SE 0.02088). The lower estimated sampling error does not guarantee a closer individual realization. Greeks and implied-volatility inversion share the constant-coefficient assumptions. [Boundary, parity, convergence and sensitivity tests](../../../apps/engine/tests/test_engineering_research.py)

## Historical account wealth and forecast calibration

All seven wealth paths start at USD 100,000 before 1,255 common US sessions in 2021–2025. The portfolio curves include the published next-close share-account costs. Terminal wealth was **USD 164,654** for regime-conditioned sizing, **USD 158,150** for pooled tail-budget sizing and **USD 224,844** for equal weighting. The primary paired Sharpe comparison has an interval spanning zero. The chart shows six selected equities on a retrospective window. [Protocol, inference and limitations](../README.md) · [Dated wealth](../results/wealth.csv)

![Net account wealth for seven allocation policies over 2021–2025.](portfolio-wealth.png)

In the forecast figure, a positive realized loss is a decline in the gross equal-dollar basket. Each line uses information through the previous observation to forecast the next loss threshold. The historical, Gaussian and five-degree-of-freedom Student models recorded **41, 38 and 46** breaches respectively against a nominal 62.75. The bars represent a hypothetical gross basket. Each share account above has its own weights, costs and cash balance. [Dated forecast ledger](../results/forecasts.csv)

![Realized one-session gross basket losses and preceding historical, Gaussian and Student 95% VaR forecasts.](forecast-losses.png)

## Reproduce

From the repository root, run the following command with a fresh output directory. It needs the bundled Treasury XML and the already-published study ledgers. It verifies the source digest, checks all 1,255 forecast clocks and breach counts, reconciles the seven terminal portfolio P&Ls, recomputes numerical checks and renders four figures at 1,440 × 736 pixels. The output JSON records dependencies and source and figure digests. Fonts and rendering libraries affect image-byte reproducibility across machines.

```powershell
.\apps\engine\.venv\Scripts\python.exe research/allocation/figures_and_rates.py --output outputs/rates-figure-replay
```
