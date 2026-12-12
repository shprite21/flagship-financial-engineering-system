"""Regular coupon-grid curve construction, cash-flow valuation and short rates."""
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.optimize import brentq, least_squares


class CurveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    par_yields: list[float] = Field(default_factory=lambda: [.04,.041,.042,.043,.044,.045,.046,.047,.048,.049],
                                   min_length=6, max_length=60)
    frequency: int = Field(2, ge=1, le=12)
    bond_coupon: float = Field(.05, ge=0, le=.5)
    face: float = Field(100, gt=0, le=1e7)
    shock_bp: float = Field(100, ge=-500, le=500)
    quote_source: str = Field("Illustrative par yields", max_length=160)
    @model_validator(mode="after")
    def admissible(self):
        if min(self.par_yields) < -.1 or max(self.par_yields) > .5:
            raise ValueError("Annual par rates must be in [-0.1, 0.5]")
        return self


def discount_curve(par, frequency):
    discounts = []
    for quote in par:
        coupon = quote/frequency
        df = (1-coupon*sum(discounts))/(1+coupon)
        if df <= 0:
            raise ValueError("Par instruments imply a nonpositive discount factor")
        discounts.append(df)
    return np.array(discounts)


def nss(times, tau, beta):
    def load(decay):
        x = times/decay
        level = -np.expm1(-x)/x
        return level, level-np.exp(-x)
    slope, hump = load(tau[0])
    design = [np.ones(len(times)), slope, hump]
    if len(tau) == 2:
        design.append(load(tau[1])[1])
    matrix = np.column_stack(design)
    return matrix @ beta if beta is not None else matrix


def fit_curve(times, zero, decays):
    def params(tau):
        design = nss(times, tau, None)
        return np.linalg.lstsq(design, zero, rcond=1e-10)[0]
    def residual(tau):
        return nss(times, tau, params(tau))-zero
    fit = least_squares(residual, decays, bounds=(.05, 50.), max_nfev=300)
    if not fit.success:
        raise ValueError("Yield curve calibration did not converge")
    return zero+fit.fun, dict(decay_years=fit.x.tolist(), beta=params(fit.x).tolist(),
                              rmse_bp=float(np.sqrt(np.mean(fit.fun**2))*10000))


def curve_study(c, cancel=lambda: False, progress=lambda *_: None):
    if cancel():
        raise InterruptedError()
    par = np.array(c.par_yields)
    times = np.arange(1,len(par)+1)/c.frequency
    dfs = discount_curve(par,c.frequency)
    zero = -np.log(dfs)/times
    forward = -np.diff(np.log(np.r_[1.,dfs]))*c.frequency
    flows = np.full(len(par), c.face*c.bond_coupon/c.frequency)
    flows[-1] += c.face
    pv = flows*dfs
    price = float(sum(pv))
    def yield_residual(y):
        return flows @ np.exp(-np.arange(1,len(par)+1)*np.log1p(y/c.frequency))-price
    upper = 1.
    while yield_residual(upper) > 0:
        upper *= 2
    ytm = brentq(yield_residual, -.99*c.frequency, upper)
    ns, ns_fit = fit_curve(times,zero,[2.])
    svensson, nss_fit = fit_curve(times,zero,[1.,7.])
    par_values = dfs + par / c.frequency * np.cumsum(dfs)
    rows = [dict(years=float(t), par_rate=float(y), discount=float(d), forward=float(f), zero=float(z),
                 nelson_siegel=float(a), svensson=float(b), cash_flow=float(cf),
                 par_value=float(par_value), discounted_cash_flow=float(cf*d))
            for t,y,d,f,z,a,b,cf,par_value in zip(times,par,dfs,forward,zero,ns,svensson,flows,par_values)]
    parallel = float(pv @ times / price)
    metrics = dict(price=price, nominal_ytm=ytm, parallel_zero_duration=parallel,
                   parallel_zero_convexity=float(pv @ (times**2)/price), dv01=parallel*price*.0001,
                   stressed_price=float(pv @ np.exp(-times*c.shock_bp/10000)),
                   max_par_repricing_error=float(np.abs(par_values-1).max()))
    progress(1,1)
    return dict(name="Coupon curve and bond sensitivity", synthetic=True, source_note=c.quote_source,
                results={"Curve": {"metrics":metrics, "nodes":rows, "calibrations":[dict(model="NS",**ns_fit),dict(model="NSS",**nss_fit)]}},
                charts=[dict(section="Curve",table="nodes",keys=["zero","forward","nelson_siegel","svensson"],
                             x="years",label="Continuously compounded rates by maturity")],
                limitations=["User-entered par-coupon scenarios on a regular grid, settlement at a coupon date, no accrued interest, stubs, credit spread or holiday adjustment. NS/NSS are descriptive fits and parameters may be weakly identified."])
