"""Close-time predictors for the registered synthetic nested direction study."""
from decimal import Decimal
from math import fsum, log, log1p, sqrt
from statistics import median

import numpy as np
from scipy.special import logsumexp, ndtr, ndtri, softmax

from data.index_chain import Digest, Instant, Record
from data.direction_panel import Panel, WEIGHT
from evidence.storage import digest

BAND = .002
START, REFIT = 160, 20
GROUPS = {
    "spot": ("gap", "intraday", "range", "five"),
    "future": ("basis",), "option": ("iv", "pcr"),
    "equity": ("breadth", "activity"), "stock_future": ("stock_basis",),
    "stock_option": ("stock_iv",), "regime": ("wide_five", "wide_breadth"),
}
COLUMNS = {f"M{i}": sum(list(GROUPS.values())[:i+1], ()) for i in range(7)}
COLUMNS["IO"] = GROUPS["spot"] + GROUPS["option"]
for excluded in ("future", "option", "equity", "stock_future"):
    COLUMNS["no_"+excluded] = tuple(k for k in COLUMNS["M5"] if k not in GROUPS[excluded])
ARMS = ("zero", "frequency", "mean", "momentum", "historical", "ewma", "iv", *COLUMNS)
Triple = tuple[float, float, float]


def label(previous, close):
    a, b = Decimal(str(previous)), Decimal(str(close))
    return 0 if b < a*Decimal(".998") else 2 if b > a*Decimal("1.002") else 1


class Row(Record):
    number: int
    end: Instant
    close: float
    change: float
    outcome: int
    wide: bool
    fields: dict[str, float | None]


def observe(panel: Panel, previous: Panel | None, rows: list[Row]):
    if panel.number != len(rows)+1 or (previous is None) != (not rows) or (
            previous and (previous.close != panel.previous or previous.expiry != panel.end)):
        raise ValueError("Discontinuous direction series")
    last = [s.close for s in previous.stocks] if previous else [100.]*50
    moves = np.array([s.close for s in panel.stocks])/last - 1
    if abs(moves@WEIGHT-(panel.close/panel.previous-1)) > 1e-11:
        raise ValueError("Inconsistent basket")
    width = log(panel.high/panel.low)
    wide = len(rows) >= 20 and width > median(r.fields["range"] for r in rows[-20:])
    change = log(panel.close/panel.previous)
    five = change+fsum(r.change for r in rows[-4:]) if len(rows) >= 4 else None
    breadth = float(WEIGHT@np.sign(moves))
    volumes = np.array([s.volume for s in panel.stocks])
    activity = float(np.sign(moves)@volumes/volumes.sum())
    basis = (None if any(s.future is None for s in panel.stocks) else
             float(WEIGHT@[s.future/s.close-1 for s in panel.stocks]))
    iv = (None if any(s.call is None for s in panel.stocks) else
          float(WEIGHT@(2*ndtri((1+np.array([s.call for s in panel.stocks]))/2))))
    fields = dict(gap=log(panel.opening/panel.previous), intraday=log(panel.close/panel.opening),
                  range=width, five=five, basis=panel.future/panel.close-1,
                  iv=float(2*ndtri((1+panel.call)/2)), pcr=panel.pe_oi/panel.ce_oi,
                  breadth=breadth, activity=activity, stock_basis=basis, stock_iv=iv,
                  wide_five=five*wide if len(rows)>=20 else None,
                  wide_breadth=breadth*wide if len(rows)>=20 else None)
    return Row(number=panel.number, end=panel.end, close=panel.close, change=change,
               outcome=label(panel.previous,panel.close), wide=wide, fields=fields)


class Fit(Record):
    model: str
    columns: tuple[str, ...]
    samples: int
    means: tuple[float, ...] = ()
    scales: tuple[float, ...] = ()
    coefficients: tuple[Triple, ...] = ()
    strongest_pair: tuple[str, str] | None = None
    correlation: float | None = None
    reason: str | None = None


class Training(Record):
    first: int
    last: int
    through: Instant
    inputs: Digest
    frequency: Triple
    fits: tuple[Fit, ...]


def solve(x, y):
    """Penalized three-logit Newton updates. Curvature includes the intercept penalty."""
    n, k = x.shape
    penalty = np.full((k, 3), 8.)
    penalty[0] = 1
    beta = np.zeros_like(penalty)
    labels = np.eye(3)[y]

    def objective(b):
        v = x@b
        return (logsumexp(v,axis=1)-v[np.arange(n),y]).sum()+.5*(penalty*b*b).sum()

    for _ in range(35):
        p = softmax(x@beta,axis=1)
        gradient = x.T@(p-labels)+penalty*beta
        if np.max(np.abs(gradient)) < 1e-7:
            return beta
        covariance = p[:,:,None]*(np.eye(3)-p[:,None,:])
        h = np.einsum("ni,nab,nj->iajb",x,covariance,x,optimize=True).reshape(3*k,3*k)
        step = np.linalg.solve(h+np.diag(penalty.ravel()),gradient.ravel()).reshape(k,3)
        old = objective(beta)
        for i in range(15):
            proposal = beta-step/(2**i)
            if objective(proposal) <= old+1e-12:
                beta = proposal
                break
        else:
            break
    raise ValueError("Nonconverged softmax fit")


def fit(name, origins, targets):
    columns = COLUMNS[name]
    pairs = [([r.fields[c] for c in columns], y) for r,y in zip(origins, targets, strict=True)
             if all(r.fields[c] is not None for c in columns)]
    info = dict(model=name, columns=columns, samples=len(pairs))
    if len(pairs)<60 or len({y for _,y in pairs})!=3:
        return Fit(**info,reason="insufficient_training")
    x = np.array([v for v,_ in pairs])
    mu, scale = x.mean(axis=0), x.std(axis=0)
    if min(scale)<1e-12:
        return Fit(**info,reason="constant_feature")
    z = (x-mu)/scale
    i,j = np.triu_indices(len(columns),1)
    corr = (z.T@z/len(pairs))[i,j]
    index = int(np.argmax(abs(corr)))
    try:
        beta = solve(np.column_stack((np.ones(len(z)),z)),np.array([y for _,y in pairs]))
    except (ValueError,ArithmeticError,np.linalg.LinAlgError):
        return Fit(**info,reason="solver_failed")
    return Fit(**info,means=tuple(mu),scales=tuple(scale),coefficients=tuple(map(tuple,beta)),
               strongest_pair=(columns[i[index]],columns[j[index]]),correlation=float(corr[index]))


def train(rows, window):
    if len(rows)<START or window not in ("rolling","expanding"):
        raise ValueError("Invalid formation")
    history = rows[-START:] if window=="rolling" else rows
    origins = history[21:-1]
    labels = [r.outcome for r in history[22:]]
    return Training(first=history[0].number,last=history[-1].number,through=history[-1].end,
                    inputs=digest([r.model_dump(mode="json") for r in history]),
                    frequency=tuple(np.bincount(labels,minlength=3)/len(labels)),
                    fits=tuple(fit(name,origins,labels) for name in COLUMNS))


class Estimate(Record):
    model: str
    probabilities: Triple | None = None
    terms: tuple[float, ...] = ()
    reason: str | None = None


class Issue(Record):
    protocol: Digest
    source: Digest
    inputs: Digest
    training: Digest
    origin: Row
    due: Instant
    estimates: tuple[Estimate, ...]


def gaussian(name, mu, sigma):
    if sigma<=1e-12:
        return Estimate(model=name,reason="zero_variance")
    a = float(ndtr((log1p(-BAND)-mu)/sigma))
    b = float(ndtr((mu-log1p(BAND))/sigma))
    return Estimate(model=name,probabilities=(a,max(0.,1-a-b),b))


def predict(rows, training):
    r = rows[-1]
    if not training.last<=r.number<training.last+REFIT or training.through>r.end:
        raise ValueError("Stale or future formation")
    moves = [s.change for s in rows[-22:]]
    sigma = sqrt(fsum(v*v for v in moves)/22)
    ewma = fsum(v*v for v in moves[:5])/5
    for v in moves[5:]:
        ewma = .94*ewma+.06*v*v
    estimates = [
        Estimate(model="zero",probabilities=(0.,1.,0.)),
        Estimate(model="frequency",probabilities=training.frequency),
        gaussian("mean",fsum(moves)/22,sigma), gaussian("momentum",r.fields["five"]/5,sigma),
        gaussian("historical",0.,sigma), gaussian("ewma",0.,sqrt(ewma)), gaussian("iv",0.,r.fields["iv"]),
    ]
    for f in training.fits:
        features = [r.fields[k] for k in f.columns]
        if f.reason or None in features:
            estimates.append(Estimate(model=f.model,reason=f.reason or "missing_feature"))
            continue
        z = np.r_[1.,(np.asarray(features)-f.means)/f.scales]
        b = np.array(f.coefficients)
        estimates.append(Estimate(model=f.model,probabilities=tuple(softmax(z@b)),
                                  terms=tuple(z*(b[:,2]-b[:,0]))))
    return tuple(estimates)
