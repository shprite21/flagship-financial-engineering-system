"""One-day risk forecasts with a loss-positive sign convention."""
import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.special import xlogy
from scipy.stats import binomtest, chi2, norm, t

from .risk_simulation import tail_losses


class CoverageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    history_id: str = ""
    window: int = Field(252, ge=60, le=756)
    confidence: float = Field(.95, ge=.9, le=.99)
    student_df: int = Field(5, ge=3, le=40)


def breach_tests(breaches, nominal):
    hits = np.asarray(breaches)
    if hits.ndim != 1 or hits.size < 2 or not np.isin(hits, [0, 1]).all() or not 0 < nominal < 1:
        raise ValueError("A binary breach sequence of length two or more and a valid tail probability are required")
    hits = hits.astype(int)
    n, k = len(hits), int(hits.sum())
    def ll(success, total, p):
        return float(xlogy(success, p) + xlogy(total-success, 1-p))
    def estimate(success, total):
        return ll(success, total, success/total) if total else 0.
    uc = max(0., 2 * (estimate(k, n) - ll(k, n, nominal)))
    counts = np.bincount(2*hits[:-1]+hits[1:], minlength=4).reshape(2, 2)
    trials = counts.sum(axis=1)
    alt = sum(estimate(success, total) for success, total in zip(counts[:, 1], trials))
    identifiable = bool(np.all(trials > 0) and np.all(counts.sum(axis=0) > 0))
    ind = max(0., 2 * (alt - estimate(counts[:, 1].sum(), n-1))) if identifiable else None
    return dict(observations=n, breaches=k, rate=k/n, transitions=counts.tolist(), kupiec_lr=uc,
                kupiec_p=float(chi2.sf(uc, 1)), exact_iid_p=float(binomtest(k, n, nominal).pvalue),
                independence_lr=ind, independence_p=float(chi2.sf(ind, 1)) if identifiable else None,
                conditional_coverage_lr=uc+ind if identifiable else None,
                conditional_coverage_p=float(chi2.sf(uc+ind, 2)) if identifiable else None)


def coverage_study(config, history, frame, cancel=lambda: False, progress=lambda *_: None):
    prices = frame[history["assets"]].to_numpy(float)
    losses = -(prices[1:]/prices[:-1]-1).mean(axis=1)
    if len(losses) < config.window+20:
        raise ValueError("At least 20 subsequent observations are required after calibration")
    prob, df = 1-config.confidence, config.student_df
    z, q = norm.isf(prob), t.isf(prob, df)
    standardized = np.sqrt((df-2)/df)
    rows = []
    for i in range(config.window, len(losses)):
        if cancel():
            raise InterruptedError()
        train = losses[i-config.window:i]
        mean, sd = train.mean(), train.std(ddof=1)
        var, es = tail_losses(train, config.confidence)
        rows.append(dict(date=str(frame.date.iloc[i+1]), information_through=str(frame.date.iloc[i]),
                         actual=float(losses[i]), historical_var=var, historical_es=es,
                         gaussian_var=float(mean+sd*z), gaussian_es=float(mean+sd*norm.pdf(z)/prob),
                         student_var=float(mean+sd*standardized*q),
                         student_es=float(mean+sd*standardized*(df+q*q)/(df-1)*t.pdf(q, df)/prob)))
        if i % 32 == 0:
            progress(i-config.window, len(losses)-config.window)
    results = {"Forecasts": {"observations": rows}}
    for kind in ("historical", "gaussian", "student"):
        breaches = [row["actual"] > row[kind+"_var"] for row in rows]
        tests = breach_tests(breaches, prob)
        counts = tests.pop("transitions")
        residual = np.array([r["actual"]-r[kind+"_var"] for r in rows])
        tests["quantile_loss"] = float(np.mean((config.confidence-(residual<0))*residual))
        results[kind] = dict(metrics=tests, transitions=[dict(previous=i, next=j, count=counts[i][j])
                                                          for i in range(2) for j in range(2)])
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+"One-session VaR coverage",
                synthetic=history["synthetic"], results=results,
                charts=[dict(section="Forecasts", table="observations", x="date",
                             keys=["actual", "historical_var", "gaussian_var", "student_var"],
                             label="Realized loss and preceding one-session VaR forecasts (fraction of NAV)")],
                limitations=["Hypothetical equal-dollar exposure reset every observation. Losses exclude costs.",
                             "The chi-square likelihood-ratio reference is asymptotic. Sparse transitions reduce power. Unidentifiable transition tests are omitted. The exact frequency test assumes independent hits."])
