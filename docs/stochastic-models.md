# Stochastic process workbench

Select **Study stochastic process convergence** in the research workbench and choose a model. The action draws synthetic paths with a local NumPy generator. Its inputs are elapsed years, coefficients and an integer seed. Three displayed paths are the first three draws. The ensemble mean, sampling errors and terminal variances use the entire run. The frozen result contains the complete input configuration and calculation source. [Implementation](../apps/engine/qresearch/processes.py) · [Independent checks](../apps/engine/tests/test_processes.py)

## Transition laws

Write $h$ for one time step, $Z$ for a fresh standard normal, $a=e^{-\kappa h}$ and $b=(1-a)/\kappa$. Brownian drivers for different steps and paths are independent. All volatilities have annual time units.

| Model | Transition used | Interpretation of inputs |
|---|---|---|
| Brownian motion with drift | $X_{t+h}=X_t+\mu h+\sigma\sqrt h Z$ | Arithmetic change in level. Unit volatility and zero drift give standard Brownian increments. |
| Geometric Brownian motion | $S_{t+h}=S_t\exp[(\mu-\sigma^2/2)h+\sigma\sqrt hZ]$ | Applying Itô's formula to $\log S$ yields the half-variance adjustment. $\mu$ is the arithmetic drift. |
| Ornstein–Uhlenbeck and Vasicek | $X_{t+h}=aX_t+(1-a)\theta+\eta\sqrt{(1-a^2)/(2\kappa)}Z$ | The integrating factor $e^{\kappa t}$ gives a Gaussian stochastic integral. Vasicek interprets $X$ as the instantaneous short rate. Both permit negative levels. |
| Cox–Ingersoll–Ross | $X_{t+h}=c\,\chi'^2_d(\lambda)$ with $c=\eta^2b/4$, $d=4\kappa\theta/\eta^2$, $\lambda=aX_t/c$ | Rate dynamics are $dX=\kappa(\theta-X)dt+\eta\sqrt X\,dW$. The exact transition preserves nonnegativity including attainable zero. At $\theta=0$, a Poisson mixture implements the point mass at zero. At $\eta=0$ the deterministic mean-reverting solution applies. |
| Heston | $V^+=\max(V_t,0)$, $V_{t+h}=V_t+\kappa(\theta-V^+)h+\eta\sqrt{V^+h}Z_v$, $S_{t+h}=S_t\exp[(\mu-V^+/2)h+\sqrt{V^+h}Z_s]$ | Full truncation retains the signed internal variance state. The coefficients and reported effective terminal variance use its positive part. $Z_v=\rho Z_s+\sqrt{1-\rho^2}Z_\perp$ permits perfectly correlated drivers at either endpoint. |
| Merton jump diffusion | Add $N m+\delta\sqrt N Z_j$ to a GBM log increment and subtract $\nu h[\exp(m+\delta^2/2)-1]$. $N$ is Poisson with mean $\nu h$. | Independent normal log jump sizes sum conditionally on the count. The compensator preserves $E[S_T]=S_0e^{\mu T}$. |

The CIR conditional distribution and Heston discretization follow published transition and approximation results. Merton's specification treats diffusion and jump events separately. [Malham and Wiese, CIR transitions](https://arxiv.org/abs/0802.4411) · [Lord, Koekkoek and van Dijk, stochastic-volatility discretization](https://doi.org/10.1080/14697680802392496) · [Merton, jump diffusion](https://doi.org/10.1016/0304-405X(76)90022-2)

## Independent benchmarks

For every path model, the terminal sample mean is compared to its theoretical expectation. OU and CIR share the mean $\theta+(X_0-\theta)e^{-\kappa T}$. The CIR variance is $\eta^2[X_0 e^{-\kappa T} b+\theta \kappa b^2/2]$, with $b$ evaluated at maturity. The Merton terminal variance follows from the second compound Poisson cumulant. Its value is $E[S_T]^2(\exp(T[\sigma^2+\nu E[(e^J-1)^2]])-1)$ for $J\sim N(m,\delta^2)$. Heston reports its arithmetic spot-mean error, effective variance-mean error, realized innovation correlation and fraction of negative raw variance steps. A reference terminal spot variance is unavailable for this Heston calculation.

For Vasicek and CIR, a unit-face bond paying one at maturity is valued by averaging $\exp(-\int_0^T r_s ds)$ under user-specified risk-neutral coefficients. The path integral uses trapezoidal quadrature. For Gaussian rates, the independent benchmark evaluates $\exp(-E[I]+\operatorname{Var}(I)/2)$, where $E[I]=\theta T+(r_0-\theta)b(T)$ and $\operatorname{Var}(I)=\eta^2\int_0^T b(u)^2du$. For CIR, substituting $P=\exp(A-Br)$ into the pricing PDE gives $B'=1-\kappa B-\eta^2B^2/2,\ A'=-\kappa\theta B$. The benchmark integrates these ordinary differential equations from zero with relative tolerance $10^{-11}$. MC standard errors condition on the grid and omit quadrature bias.

The GBM convergence experiment couples all time grids. Each coarse Brownian increment sums the fine increments that cover it. Euler–Maruyama multiplies the current spot by $1+\mu h+\sigma\Delta W$. Milstein adds $\sigma^2[(\Delta W)^2-h]/2$ to the multiplier. The error metric is terminal RMS relative to the exact solution driven by the identical Brownian endpoint, in spot units. The expected strong orders for this smooth scalar model are one half and one. [Higham, numerical simulation of SDEs](https://doi.org/10.1137/S0036144500378302)

The separate sampling table holds the grid fixed and grows the number of paths. The theoretical standard error of the ordinary mean equals $\sqrt{\operatorname{Var}(S_T)/N}$. Antithetic sampling reports the standard deviation of independent pair means divided by the square root of the pair count. The control variate subtracts $\beta W_T$ with the known optimal $\beta=\sigma E[S_T]$, obtained from the lognormal moment-generating function. Each estimator uses the same number of terminal payoff evaluations. Realized errors can grow between sample sizes even as precision improves.

## Reproduce the numerical experiment

With the locked engine environment, run these commands from `apps/engine` in PowerShell.

~~~powershell
.\.venv\Scripts\python.exe -m pytest tests/test_processes.py -o addopts='' -q
.\.venv\Scripts\python.exe -c "from qresearch.processes import ProcessConfig, process_study; s=process_study(ProcessConfig())['results']['Process']; print(s['refinement'], s['sampling'], s['estimators'])"
.\.venv\Scripts\python.exe -c "from qresearch.processes import ProcessConfig, process_study; print({m: process_study(ProcessConfig(model=m))['results']['Process']['discount_bond'] for m in ('vasicek','cir')})"
~~~

With seed 117, one year, 8,192 paths, $S_0=100$, $\mu=.04$ and $\sigma=.20$, the measured grid errors were

| Steps | Euler RMS | Milstein RMS |
|---:|---:|---:|
| 16 | 0.74698 | 0.05855 |
| 32 | 0.53621 | 0.02936 |
| 64 | 0.37807 | 0.01467 |

The ordinary mean of 103.86072 had standard error 0.23047 against a theoretical mean of 104.08108. The antithetic and control estimates were 104.04871 and 104.05361 with standard errors of 0.04568 and 0.03232. At the default short-rate parameters the Vasicek bond estimate was 0.966645 with standard error 0.000375 against 0.966381. The CIR estimate was 0.965702 with standard error 0.000069 against 0.965798.

## Parameter estimation and limits

The workbench accepts scenario parameters. To estimate GBM from equally spaced adjusted closes, fit Gaussian log returns, divide their variance by the elapsed interval to obtain $\sigma^2$, then add $\sigma^2/2$ to annualized average log growth. For a regular OU sample, fit $X_{t+h}=\alpha+\beta X_t+\epsilon$ on the formation window. When $0<\beta<1$, recover $\kappa=-\log(\beta)/h$, $\theta=\alpha/(1-\beta)$ and $\eta^2=2\kappa\operatorname{Var}(\epsilon)/(1-\beta^2)$. Irregular observations require transition-specific elapsed times. A small estimated mean-reversion speed gives a weakly identified long-run level.

CIR likelihood estimation uses the complete noncentral chi-square transition, including boundary behavior. Heston and Merton option-surface fitting requires observed bid/ask data, maturities, discount factors and dividend conventions. Historical and risk-neutral calibrations have different target measures. This release leaves those calibrations to a separately recorded experiment. The examples above are synthetic numerical checks. The Feller condition $2\kappa\theta\ge\eta^2$ diagnoses the square-root boundary. A standard error alone cannot detect Heston discretization bias. Use a finer grid to evaluate the sensitivity, especially at high volatility of variance or low spot variance. Finite-sample tail estimates become unstable when jump probabilities are very small.
