# Does regime conditioning improve a tail-budgeted portfolio?

Across 1,255 historical US equity sessions from January 4, 2021 through December 31, 2025, the regime-conditioned policy earned a net annualized Sharpe of **0.927**, compared with **0.870** for the same policy fitted with equal observation weights. Its maximum drawdown was deeper. The paired difference of **+0.057** had a 95% circular-block bootstrap interval of **[−0.135, +0.235]**. This sample leaves the proposed benefit unresolved. [Frozen protocol](protocol.json) · [Computed results](results/summary.json)

| Policy | Net annualized Sharpe | Net CAGR | Maximum drawdown |
|---|---:|---:|---:|
| Equal weights | 1.461 | 17.67% | −11.17% |
| Static mean–variance | 1.120 | 13.77% | −14.58% |
| Rolling mean–variance | 0.897 | 10.48% | −17.12% |
| Rolling equal risk contribution | 1.351 | 15.56% | −12.03% |
| Static minimum CVaR | 1.041 | 14.71% | −17.72% |
| Rolling mean–variance with pooled ES budget | 0.870 | 9.64% | −17.13% |
| Regime-conditioned mean–variance with conditional ES budget | 0.927 | 10.53% | −18.51% |

## Experimental design

The question concerns **allocation**, holding the universe, exposure ceiling, execution rules and dates fixed. KO, XOM, JPM, MSFT, JNJ and WMT are the same six survivors used in the earlier strategy study. Every 21 sessions each rolling policy fits the trailing 504 simple daily returns. Static allocations freeze their formation estimates. All seven policies maintain their latest target weights daily. The common share engine freezes whole-share quantities at decision close, checks cash and gross limits at the following close, and charges 2 bp commission plus 3 bp adverse slippage. Initial capital is USD 100,000. Maximum risky investment is 90%, with residual cash at zero interest. The first OOS session includes entry costs. [Dated estimates, holdings weights and execution eligibility](results/decisions.json) · [Net wealth ledgers](results/wealth.csv)

### Covariance and tail constraints

For scenario probabilities $m_i$, compute the weighted mean and covariance $C$ and use $0.8C+0.2\operatorname{diag}(C)$. On the long-only unit simplex the mean–variance policy minimizes $4 w^T C_{shrunk} w - 0.25(\mu-\bar\mu)^T w$. The mean shrinkage, diagonal shrinkage and risk aversion are fixed design choices. Static minimum CVaR solves the linear epigraph program for the worst 5% of losses. Equal risk contribution solves $x_j(Cx)_j=1/n$ by positive coordinate updates, then normalizes $x$.

The two-state observation model uses zero-centered normal densities for the equal-weight market return, with scales 0.65 and 1.8 times its formation volatility. The quiet-to-stress transition probability is 0.03 and stress-to-quiet is 0.12. Forward filtering gives the state probability at each observed close. The next-state predictive mixture weights two historical scenario distributions formed from those filtered probabilities. A uniform pseudocount of one per state stabilizes the estimates. The training-window scale is known at each refit. These are specified regime parameters, without a retrospective smoother or EM model selection.

For each fitted risky portfolio, integrate the worst 5% of the weighted empirical loss distribution, including fractional mass at the boundary. Multiply portfolio weights by the smaller of 0.9 and the ratio of the 2% daily loss budget to its positive fitted ES. A nonpositive ES takes the exposure ceiling. This sizing rule constrains risk along the fitted portfolio's allocation direction. Realized losses can exceed the in-sample budget. The pooled control uses the identical procedure with uniform scenario probabilities. [Allocation implementation](../../apps/engine/qresearch/allocation_study.py)

### Inference and risk calibration

The single prespecified contrast resamples paired daily net returns in 20-session circular blocks, with 3,999 replicates and seed 9071. The interval conditions on the fitted strategies. Universe selection, source revisions and researcher familiarity with this period limit external validity. The remaining policy comparisons are descriptive. Equal weighting had the highest Sharpe in this window.

A separate equal-dollar basket compares the next session's gross realized loss with historical, Gaussian and standardized Student-t (5 degrees of freedom) 95% VaR. The 504-session forecasts and realized losses share the same evaluation dates as the accounts. The models produced respectively 41, 38 and 46 breaches against a nominal 62.75. The Student-t model's independence-test p-value was 0.029. Coverage statistics use asymptotic likelihood-ratio tests and the exact frequency test assumes independent hits. Gross hypothetical basket losses measure a different quantity from net account P&L. [Forecast ledger](results/forecasts.csv) · [Coverage likelihoods and transitions](../../apps/engine/qresearch/coverage.py)

## Numerical verification and reproduction

The tests compare SLSQP and the CVaR linear program against independent CVXPY/Clarabel formulations. For diagonal covariance they verify that equal-risk weights are proportional to inverse volatility. Mutating future returns checks earlier orders, account wealth and forecast alignment. The study also prices an illustrative European put and a coupon bond. At 128 steps the binomial, trinomial and implicit PDE European errors were −0.01561, −0.00781 and −0.01025 per unit against a BSM price of 5.57353. The trinomial American value was 6.08429. The synthetic bond priced at 100.44208 per 100 face and at 96.04614 after a parallel +100 bp zero-rate shock. [Numerical checks](../../apps/engine/tests/test_engineering_research.py)

From the checkout root, verify the published ledgers with standard Python. The second command requires the exact historical adjusted price panel and matching provider manifest from the earlier validation study. Use a fresh output directory for a full replay. The summary records source, package and input fingerprints. The elapsed time measures one invocation and varies by host.

```powershell
python research/allocation/verify.py
.\apps\engine\.venv\Scripts\python.exe research/allocation/run.py --prices "C:/quant/paper/data/processed/adj_close.csv" --manifest "C:/quant/paper/data/manifest.json" --output "outputs/allocation-replay"
python research/allocation/verify.py --results outputs/allocation-replay
```

For a subscription-free interactive run, generate a seeded multi-asset history under **Research evidence → Open workbench → Advanced**, then select **Compare regime-conditioned allocations**. The default 600 synthetic observations support the default 252-return training window. The synthetic model is a separate mechanics demonstration. Original vendor price levels and household records are excluded from the shared results.
