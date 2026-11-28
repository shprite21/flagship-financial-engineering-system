"""Point-in-time allocation and risk for a reconstructed, long-only INR account.

Marks are a panel of fresh observations on supplied session labels. Omit absent
marks rather than carrying them forward for estimation. All weights below use
total account NAV, including cash and unsettled amounts, unless labeled otherwise.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_DOWN
from math import isfinite, sqrt

import numpy as np
from scipy.optimize import linprog, minimize
from scipy.stats import norm

from qresearch.risk_simulation import tail_losses


YEAR = 252
MIN_OBS = 20
UNKNOWN = "Unclassified"
DIMENSIONS = ("asset_class", "sector", "market_cap")


def _number(value):
    if value is None or value == "":
        return None
    number = float(value)
    if not isfinite(number):
        raise ValueError("Research inputs must be finite")
    return number


def _day(value):
    return date.fromisoformat(str(value)).isoformat()


def _unavailable(reason):
    return {"status": "unavailable", "reason": reason}


def _positions(rows):
    positions = {}
    for row in rows:
        name = row["instrument"]
        if not name:
            raise ValueError("A position requires an instrument")
        initial = {"value": 0., "units": 0., "wrapper": None, "precision": None}
        target = positions.setdefault(name, initial)
        for key in ("value", "units"):
            number = _number(row.get(key))
            if number is not None and number < 0:
                raise ValueError("Personal portfolio research requires long-only positions")
            previous = target[key]
            target[key] = None if number is None or previous is None else previous + number
        for key in ("wrapper", "precision"):
            if row.get(key) is not None:
                if target[key] not in (None, row[key]):
                    raise ValueError("Conflicting instrument metadata")
                target[key] = row[key]
    return {k: v for k, v in sorted(positions.items()) if v["value"] != 0 or v["units"]}


def _dated_rows(rows, as_of, grouped=False):
    """A revision replaces a complete disclosure. Effective and publication dates both bind."""
    selected = {}
    for row in rows:
        effective = _day(row["date"])
        published = _day(str(row.get("published") or effective)[:10])
        if max(effective, published) > as_of:
            continue
        key = row["instrument"]
        vintage = (effective, published)
        if key not in selected or selected[key][0] < vintage:
            selected[key] = (vintage, [row])
        elif selected[key][0] == vintage:
            selected[key][1].append(row)
    if grouped:
        return {k: v[1] for k, v in selected.items()}
    for _, items in selected.values():
        if any(row != items[0] for row in items):
            raise ValueError("Conflicting classification records for one vintage")
    return {k: v[1][0] for k, v in selected.items()}


def _fund(wrapper):
    return str(wrapper or "").strip().lower().replace("_", " ") in {
        "etf", "fund", "mutual fund", "mf", "mutualfund",
    }


def _exposures(positions, classifications, disclosures, as_of):
    classes = _dated_rows(classifications, as_of)
    books = _dated_rows(disclosures, as_of, grouped=True)

    def leaves(name, scale, path):
        if name in path or len(path) >= 12:
            raise ValueError("Cyclic or excessively nested fund disclosure")
        info = classes.get(name, {})
        wrapper = info.get("wrapper") or positions.get(name, {}).get("wrapper")
        if name not in books:
            yield (None if _fund(wrapper) else name), scale, info, _fund(wrapper)
            return
        weights = [(_number(r["weight"]), r["underlying"]) for r in books[name]]
        if (any(w is None or w < 0 or w > 1 or not a for w, a in weights)
                or len(set(a for _, a in weights)) != len(weights)
                or sum(w for w, _ in weights) > 1 + 1e-10):
            raise ValueError("Disclosure requires unique constituents and fractional weights summing to at most one")
        for w, underlying in weights:
            if w:
                yield from leaves(underlying, scale * w, (*path, name))
        remainder = 1 - sum(w for w, _ in weights)
        if remainder > 1e-10:
            yield None, scale * remainder, info, True

    return {name: list(leaves(name, 1., ())) for name in positions}, classes


def _allocation(positions, weights, exposures, classes):
    wrappers = defaultdict(float)
    totals = {dim: defaultdict(float) for dim in DIMENSIONS}
    owners = defaultdict(lambda: defaultdict(float))
    loadings = {}
    uncovered = 0.
    fund_weight = 0.
    classified_equity = defaultdict(float)
    for asset, w in weights.items():
        wrapper = classes.get(asset, {}).get("wrapper") or positions[asset]["wrapper"] or UNKNOWN
        wrappers[wrapper] += w
        if _fund(wrapper):
            fund_weight += w
        dimensions = {dim: defaultdict(float) for dim in DIMENSIONS}
        for name, fraction, info, opaque in exposures[asset]:
            amount = w * fraction
            if opaque:
                uncovered += amount
            if name is not None:
                owners[name][asset] += amount
            for dim in DIMENSIONS:
                label = info.get(dim) or UNKNOWN
                dimensions[dim][label] += fraction
                totals[dim][label] += amount
            if str(info.get("asset_class", "")).lower() == "equity" and info.get("sector"):
                classified_equity[info["sector"]] += amount
        loadings[asset] = dimensions
    residual = 1 - sum(weights.values())
    totals["asset_class"]["Cash and net unsettled"] += residual
    # Undisclosed fund constituents do not acquire fictional names or enter name HHI.
    amounts = sorted(((name, sum(sources.values())) for name, sources in owners.items()),
                     key=lambda x: (-x[1], x[0]))
    overlaps = []
    for name, sources in owners.items():
        if len(sources) > 1:
            overlaps.append({"underlying": name, "weight": sum(sources.values()), "via": dict(sources)})
    equity_nav = sum(classified_equity.values())
    allocation = dict(
        status="available", denominator="total account NAV", wrapper=dict(wrappers),
        **{dim: dict(rows) for dim, rows in totals.items()}, unclassified_weight=totals["asset_class"][UNKNOWN],
        known_underlying_weight=sum(w for _, w in amounts), undisclosed_fund_weight=uncovered,
        fund_lookthrough_coverage=(1 - uncovered / fund_weight) if fund_weight > 0 else None,
        residual_cash_and_unsettled_weight=residual, classified_equity_weight=equity_nav,
        sector_share_of_classified_equity={k: v / equity_nav for k, v in classified_equity.items()} if equity_nav else {},
        concentration={"top_five": sum(w for _, w in amounts[:5]), "top_ten": sum(w for _, w in amounts[:10]),
                       "hhi": sum(w*w for _, w in amounts),
                       "basis": "identified underlying securities / total NAV; partial disclosures give lower bounds"},
        holdings_concentration={"top_five": sum(sorted(weights.values(), reverse=True)[:5]),
                                "top_ten": sum(sorted(weights.values(), reverse=True)[:10]),
                                "hhi": sum(w*w for w in weights.values())},
        overlap=sorted(overlaps, key=lambda r: -r["weight"]),
    )
    return allocation, loadings


def allocation_history(snapshots, classifications=(), disclosures=()):
    """Each dated snapshot supplies actual positions and NAV at that close."""
    output = []
    for row in sorted(snapshots, key=lambda r: r["date"]):
        day = _day(row["date"])
        pos = _positions(row["positions"])
        nav = _number(row.get("nav"))
        if nav is None or nav <= 0 or any(p["value"] is None for p in pos.values()):
            output.append(dict(date=day, **_unavailable("Complete nonzero NAV and marks required")))
            continue
        exposures, classes = _exposures(pos, classifications, disclosures, day)
        allocation, _ = _allocation(pos, {k: p["value"]/nav for k, p in pos.items()}, exposures, classes)
        output.append(dict(date=day, **allocation))
    return output


def _tails(returns, nav, pnl=None):
    rows = []
    for confidence, minimum in ((.95, 100), (.99, 500)):
        n = len(returns)
        row = {"confidence": confidence, "observations": n, "tail_mass": n * (1 - confidence),
               "minimum_observations": minimum, "minimum_tail_observations": 5,
               "tail_count": int(np.ceil(round(n * (1 - confidence), 10))),
               "loss_sign": "positive is loss; negative is gain", "var_pct": None, "es_pct": None,
               "var_inr": None, "es_inr": None}
        if n < minimum:
            row.update(_unavailable("At least five observations of empirical tail mass required"))
        else:
            var, es = tail_losses(-np.asarray(returns), confidence)
            row.update(status="available", var_pct=var, es_pct=es)
            if pnl is not None:
                if len(pnl) == n:
                    row["var_inr"], row["es_inr"] = tail_losses(-np.asarray(pnl), confidence)
                else:
                    row["inr_reason"] = "Dated flow-adjusted INR gains required on every observation"
            elif nav is not None:
                row.update(var_inr=var * nav, es_inr=es * nav)
        rows.append(row)
    return rows


def _return_stats(returns, dates, nav, options, pnl=None):
    returns = np.asarray(returns, dtype=float)
    target = float(options["downside_target"])
    daily_target = (1 + target) ** (1 / YEAR) - 1
    result = {"observations": len(returns), "first": dates[0] if dates else None, "last": dates[-1] if dates else None,
              "annualization": YEAR, "downside_target_annual": target, "volatility": None, "downside_deviation": None,
              "rolling_21": [], "tails": _tails(returns, nav, pnl)}
    if len(returns) >= MIN_OBS:
        result.update(status="available", volatility=float(returns.std(ddof=1) * sqrt(YEAR)),
                      downside_deviation=float(sqrt(np.mean(np.minimum(returns - daily_target, 0) ** 2) * YEAR)))
        for i in range(20, len(returns)):
            result["rolling_21"].append({"date": dates[i], "volatility": float(returns[i-20:i+1].std(ddof=1) * sqrt(YEAR))})
    else:
        result.update(_unavailable(f"At least {MIN_OBS} observed returns required"))
    return result


def _covariance_report(cov, assets, w, loadings):
    variance = max(float(w @ cov @ w), 0.)
    vol = sqrt(variance)
    sd = np.sqrt(np.diag(cov))
    denom = np.outer(sd, sd)
    corr = np.divide(cov, denom, out=np.zeros_like(cov), where=denom > 0)
    marginal = (cov @ w / vol) if vol > 1e-12 else None
    entries = {}
    groups = {dim: defaultdict(float) for dim in ("asset_class", "sector")}
    for i, name in enumerate(assets):
        risk = float(w[i] * marginal[i]) if marginal is not None else None
        entries[name] = {"weight": float(w[i]), "marginal": float(marginal[i]) if marginal is not None else None,
                         "component": risk, "share": risk / vol if risk is not None else None}
        if risk is not None:
            for dim in groups:
                for label, fraction in loadings[name][dim].items():
                    groups[dim][label] += risk * fraction
    if marginal is not None and not np.isclose(sum(e["component"] for e in entries.values()), vol, rtol=1e-9, atol=1e-12):
        raise ArithmeticError("Component volatility failed to reconcile")
    return {"assets": assets, "annual_covariance": cov.tolist(),
            "correlation": [[float(corr[i,j]) if denom[i,j] > 0 else None for j in range(len(w))] for i in range(len(w))],
            "volatility": vol, "contributions": entries, "group_components": {k: dict(v) for k, v in groups.items()},
            "group_method": "Wrapper risk distributed pro rata to disclosed weights; constituent-level covariance is unobserved"}


def _panel(marks, positions, as_of, window):
    days = sorted(day for day in marks if _day(day) <= as_of)[-window-1:]
    assets = list(positions)
    rows = [[_number(marks[d].get(a)) for a in assets] for d in days]
    prices = np.array(rows, dtype=float).reshape(len(days), len(assets))
    if (prices <= 0).any():
        raise ValueError("Price and NAV observations must be positive")
    observations = prices[1:] / prices[:-1] - 1
    # Exclude an asset only by an ex-ante individual coverage rule. Subsequent
    # complete-case filtering neither substitutes zeros nor renormalizes weights.
    used = np.isfinite(observations).sum(axis=0) >= MIN_OBS
    returns = observations[:, used]
    common = np.isfinite(returns).all(axis=1) if used.any() else np.zeros(len(returns), dtype=bool)
    return ([a for a, keep in zip(assets, used) if keep], [d for d, keep in zip(days[1:], common) if keep],
            returns[common])


def _price_shocks(weights, loadings, nav, shocks):
    result = []
    for shock in shocks:
        kind, label, change = shock["kind"], shock.get("target"), _number(shock["change"])
        if kind not in {"market", "holding", "asset_class", "sector"} or change is None or change < -1:
            raise ValueError("Invalid one-period price shock")
        if kind == "holding" and label not in weights:
            raise ValueError("Unknown holding for scenario")
        fractions = {a: (1. if kind == "market" else float(a == label) if kind == "holding"
                         else loadings[a][kind].get(label, 0.)) for a in weights}
        affected = {a: weights[a] * fraction for a, fraction in fractions.items() if fraction}
        result.append(dict(kind=kind, target=label, change=change, affected_weights=affected,
                           affected_weight=sum(affected.values()), pnl_inr=nav * change * sum(affected.values()),
                           horizon="one period", held_constant="Units, residual cash, and all other exposures"))
    return result


def _model_shocks(cov, w, nav, options):
    strength = options["correlation_spike"]
    vol_multiple = options["volatility_multiple"]
    sd = np.sqrt(np.diag(cov))
    cases = {"Baseline": cov, "Volatility scaled": cov * vol_multiple**2,
             "Correlation toward +1": (1-strength)*cov + strength*np.outer(sd, sd)}
    return [dict(name=name, volatility=float(sqrt(max(w @ matrix @ w, 0))),
                 gaussian_95_var_inr=float(norm.ppf(.95) * sqrt(max(w @ matrix @ w, 0)/YEAR) * nav),
                 assumptions="One session, zero-mean Gaussian return; current weights and cash fixed")
            for name, matrix in cases.items()]


def _factors(actual, factors, as_of, window):
    series = {day: row for day, row in (factors or {}).items() if _day(day) <= as_of}
    names = sorted({k for row in series.values() for k in row})
    joint = [d for d in sorted(actual.keys() & series.keys())[-window:]
             if all(series[d].get(k) is not None for k in names)]
    result = {"proxies": names, "observations": len(joint), "beta": None,
              "basis": "Dated imported factor returns and reconstructed flow-adjusted portfolio returns"}
    # Single-factor beta has its own coverage even if another factor is sparse.
    market_dates = [d for d in sorted(actual.keys() & series.keys())[-window:] if series[d].get("market") is not None]
    if len(market_dates) >= MIN_OBS:
        market = np.asarray([_number(series[d]["market"]) for d in market_dates])
        if market.std() > 1e-12:
            result["beta"] = float(np.cov(market, [actual[d] for d in market_dates])[0, 1] / np.var(market, ddof=1))
    result["beta_observations"] = len(market_dates)
    result["beta_reason"] = None if result["beta"] is not None else "Insufficient common market returns or zero market variance"
    if not names or len(joint) < max(30, 5 * (len(names)+1)):
        result.update(_unavailable("Require at least 30 common returns and five observations per fitted coefficient"))
    else:
        X = np.array([[1., *[_number(series[d][k]) for k in names]] for d in joint])
        if np.linalg.matrix_rank(X) != X.shape[1]:
            result.update(_unavailable("Factor matrix is rank deficient"))
        else:
            y = np.array([actual[d] for d in joint])
            coef = np.linalg.lstsq(X, y, rcond=None)[0]
            residual = y - X @ coef
            scores = X * residual[:, None]
            lag = int(4 * (len(y)/100.)**(2/9))
            meat = scores.T @ scores
            for l in range(1, lag+1):
                gamma = scores[l:].T @ scores[:-l]
                meat += (1.-l/(lag+1.)) * (gamma + gamma.T)
            bread = np.linalg.pinv(X.T @ X)
            se = np.sqrt(np.maximum(0, np.diag(bread @ meat @ bread)))
            result.update(status="available", first=joint[0], last=joint[-1], method="OLS with intercept, Newey-West 95% intervals",
                          hac_lags=lag, coefficients={k: dict(estimate=float(b), lower=float(b-1.96*s), upper=float(b+1.96*s))
                                                     for k, b, s in zip(["intercept", *names], coef, se)})
    market = [(d, _number(row["market"])) for d, row in sorted(series.items()) if row.get("market") is not None]
    # At each close compare trailing 21-day volatility to earlier trailing observations only.
    levels, regimes = [], []
    for t in range(20, len(market)):
        level = float(np.std([v for _, v in market[t-20:t+1]], ddof=1)*sqrt(YEAR))
        if len(levels) >= 63:
            threshold = float(np.median(levels[-252:]))
            regimes.append(dict(date=market[t][0], volatility=level, threshold=threshold,
                                regime="higher volatility" if level > threshold else "lower volatility"))
        levels.append(level)
    return result, dict(status="available" if regimes else "unavailable", observations=len(market),
                        method="21 observed market returns through close vs median of 63–252 prior rolling observations",
                        reason=None if regimes else "At least 84 dated market returns required", rows=regimes[-window:])


def _trade_simulation(weights, positions, decision, nav, simulation, fee_bps):
    """Freeze quantities at decision close, then cross at next eligible observed marks."""
    future = sorted(_day(d) for d in simulation.get("sessions", []) if _day(d) > decision)
    if not future:
        return _unavailable("Supply the next eligible execution session after the decision close")
    day = future[0]
    prices = simulation.get("execution_prices", {}).get(day, {})
    cash_input = _number(simulation.get("settled_cash"))
    if cash_input is None or cash_input < 0:
        return _unavailable("A nonnegative settled cash balance at execution is required")
    cash = Decimal(str(cash_input))
    fee_rate = Decimal(str(fee_bps)) / 10000
    requests = []
    for asset, weight in weights.items():
        p = positions[asset]
        decision_price = _number(simulation.get("decision_prices", {}).get(asset))
        exec_price = _number(prices.get(asset))
        if not decision_price or not exec_price or min(decision_price, exec_price) <= 0 or p["units"] is None:
            return _unavailable("Units and observed decision and next-session execution prices required for each instrument")
        precision = p.get("precision")
        if precision is None:
            precision = 3 if str(p.get("wrapper", "")).lower().replace("_", " ") in {"fund", "mf", "mutual fund", "mutualfund"} else 0
        if not isinstance(precision, int) or not 0 <= precision <= 8:
            raise ValueError("Instrument precision must be an integer from 0 to 8")
        tick = Decimal(1).scaleb(-precision)
        existing = Decimal(str(p["units"]))
        if existing.quantize(tick, rounding=ROUND_DOWN) != existing:
            return _unavailable("Held units exceed configured instrument precision")
        desired = (Decimal(str(nav)) * Decimal(str(float(weight))) / Decimal(str(decision_price))).quantize(tick, rounding=ROUND_DOWN)
        requests.append(((desired-existing).quantize(tick), asset, Decimal(str(exec_price)), tick))
    fills, pending, fees, turnover = [], Decimal(0), Decimal(0), Decimal(0)
    for quantity, asset, price, tick in sorted(requests, key=lambda entry: (entry[0] >= 0, entry[1])):
        filled = quantity
        if quantity > 0:
            affordable = (cash / (price*(1+fee_rate))).quantize(tick, rounding=ROUND_DOWN)
            filled = min(quantity, affordable)
        traded = abs(filled) * price
        fee = traded * fee_rate
        if filled > 0:
            cash -= traded + fee
        else:
            pending += traded - fee
        fees += fee
        turnover += traded
        fills.append(dict(instrument=asset, requested=str(quantity), filled=str(filled), price=str(price), cost_inr=str(fee)))
    return dict(status="simulated", decision_date=decision, execution_date=day, fills=fills,
                costs_inr=str(fees), gross_turnover=float(turnover/Decimal(str(nav))),
                residual_settled_cash=str(cash), unsettled_sale_proceeds=str(pending),
                assumptions="Decision-close units frozen. Sell proceeds unsettled; buy priority in instrument order. User-supplied eligible sessions and observed execution prices.")


def _construction(assets, mean, cov, current, loadings, positions, nav, decision, options):
    cap, rf = options["max_weight"], options["risk_free_rate"]
    fee_bps, target = options["fee_bps"], options["target_volatility"]
    n = len(assets)
    groups = options.get("group_limits", [])
    checks, bounds = [], []
    construction = {"as_of": decision, "expected_returns": "annualized arithmetic sample mean", "covariance": "diagonal shrinkage",
                    "risk_free_rate": rf, "max_weight": cap, "group_limits": groups,
                    "target_volatility": target, "fee_bps": fee_bps,
                    "turnover_basis": "gross sum of absolute security weight changes / total NAV",
                    "cost_basis": "one-way bps on gross turnover at decision NAV", "alternatives": {}}
    names = ("Equal weight", "Global minimum variance", "Maximum Sharpe", "Risk parity", "Volatility targeting")
    rows = construction["alternatives"]

    def compare(w, solver):
        vol = sqrt(max(float(w @ cov @ w), 0))
        cash = max(1-float(w.sum()), 0)
        ret = float(w @ mean + cash * rf)
        turnover = float(np.abs(w-current).sum())
        result = dict(status="estimated", solver=solver, weights=dict(zip(assets, map(float, w))),
                      residual_cash_weight=float(1-w.sum()), annual_expected_return=ret, annual_volatility=vol,
                      sharpe=(ret-rf)/vol if vol > 1e-12 else None, gross_turnover=turnover,
                      estimated_cost_inr=turnover*fee_bps/10000*nav)
        return result

    rows["Current allocation"] = compare(current, "Reconstructed account")
    for limit in groups:
        dim, label, maximum = limit["dimension"], limit["label"], _number(limit["maximum"])
        if dim not in DIMENSIONS or maximum is None or not 0 <= maximum <= 1:
            raise ValueError("Invalid group weight limit")
        if any(loadings[a][dim].get(UNKNOWN, 0) > 1e-10 for a in assets):
            for name in names:
                rows[name] = _unavailable(f"Complete {dim} classification required to enforce {label} cap")
            return construction
        checks.append([loadings[a][dim].get(label, 0) for a in assets])
        bounds.append(maximum)
    A = np.asarray(checks, dtype=float).reshape(-1, n)
    b = np.asarray(bounds, dtype=float)
    feasibility = linprog(np.zeros(n), A_ub=A if checks else None, b_ub=b if checks else None,
                          A_eq=np.ones((1,n)), b_eq=[1.], bounds=[(0,cap)]*n, method="highs")
    if not feasibility.success:
        for name in names:
            rows[name] = _unavailable("Fully invested long-only security budget infeasible under configured limits")
        return construction

    def valid(w):
        return (np.all(np.isfinite(w)) and abs(w.sum()-1) < 1e-7 and np.min(w) >= -1e-8 and
                np.max(w) <= cap+1e-8 and np.all(A@w <= b+1e-8))

    equal = np.full(n, 1/n)
    initial = equal if valid(equal) else feasibility.x
    constraints = [{"type": "eq", "fun": lambda w: w.sum()-1., "jac": lambda w: np.ones(n)}]
    if checks:
        constraints.append({"type": "ineq", "fun": lambda w: b-A@w, "jac": lambda w: -A})
    scale = max(np.diag(cov).max(), 1e-14)
    scaled = cov / scale
    def solve(fun, x0):
        result = minimize(fun, x0, method="SLSQP", bounds=[(0, cap)]*n, constraints=constraints,
                          options={"maxiter": 500, "ftol": 1e-12})
        if not result.success or not valid(result.x):
            raise ValueError("SLSQP did not converge to feasible weights")
        return np.maximum(result.x, 0)

    choices = {}
    if valid(equal):
        choices["Equal weight"] = (equal, "1/n")
    else:
        rows["Equal weight"] = _unavailable("Equal weights violate a configured limit")
    try:
        if checks:
            gmv = solve(lambda w: float(w @ scaled @ w), initial)
            solver = "Constrained SLSQP"
        else:
            try:
                from qresearch.modeling import efficient_weights
                gmv = efficient_weights(mean, cov, cap, 2)[0][0]
                solver = "Shared efficient frontier, minimum-variance endpoint"
            except (ImportError, OSError, ValueError):
                gmv = solve(lambda w: float(w @ scaled @ w), initial)
                solver = "SLSQP fallback after shared frontier unavailable"
        choices["Global minimum variance"] = (gmv, solver)
    except ValueError as exc:
        rows["Global minimum variance"] = _unavailable(str(exc))
        gmv = initial
    try:
        def negative_sharpe(w):
            vol = sqrt(max(float(w@cov@w), 0))
            return -(w@mean-rf)/max(vol, 1e-12)
        if scale <= 1e-14:
            raise ValueError("All observed returns have zero variance")
        candidates = []
        # GMV and a maximum-mean feasible corner give distinct starting points for a nonconvex Sharpe objective.
        high = linprog(-mean, A_ub=A if checks else None, b_ub=b if checks else None,
                       A_eq=np.ones((1,n)), b_eq=[1.], bounds=[(0,cap)]*n, method="highs")
        for start in (gmv, initial, high.x if high.success else initial):
            try:
                candidate = solve(negative_sharpe, start)
            except ValueError:
                continue
            if candidate@cov@candidate > 1e-16:
                candidates.append(candidate)
        if not candidates:
            raise ValueError("No finite positive-volatility Sharpe solution")
        choices["Maximum Sharpe"] = (min(candidates, key=negative_sharpe), "Multi-start constrained SLSQP")
    except ValueError as exc:
        rows["Maximum Sharpe"] = _unavailable(str(exc))
    try:
        if (np.diag(cov) < 1e-14).any():
            raise ValueError("Positive asset variances required for comparable risk budgets")
        def parity_loss(w):
            contrib = w * (scaled @ w)
            total = float(contrib.sum())
            return float(np.sum((contrib / total - 1/n)**2)) if total > 1e-14 else 1e6
        from portfolio.allocation import AllocationConfig, RiskParityAllocator
        shared = RiskParityAllocator(AllocationConfig(long_only=True, min_weight=0., max_weight=cap))
        warm = shared._solve(scaled, assets).to_numpy(dtype=float)
        parity = solve(parity_loss, warm if valid(warm) else initial)
        if parity @ cov @ parity <= 1e-16:
            raise ValueError("Portfolio variance is zero at the fitted risk budget")
        choices["Risk parity"] = (parity, "Shared risk-parity initialization, constrained risk-budget least squares")
        vol = sqrt(float(parity @ cov @ parity))
        choices["Volatility targeting"] = (parity * min(1., target/vol), "Scale risk-parity sleeve; residual in cash, no borrowing")
    except ValueError as exc:
        rows["Risk parity"] = rows["Volatility targeting"] = _unavailable(str(exc))
    for name, (w, solver) in choices.items():
        rows[name] = compare(w, solver)
        if name == "Risk parity":
            rows[name]["max_risk_budget_deviation"] = float(np.abs(w*(cov@w)/(w@cov@w)-1/n).max())
        if options.get("execution"):
            rows[name]["rebalance"] = _trade_simulation(dict(zip(assets, w)), positions, decision, nav, options["execution"], fee_bps)
    return construction


def _options(options):
    defaults = dict(window=756, shrinkage=.2, risk_free_rate=0., downside_target=0.,
                    target_volatility=.12, max_weight=1., fee_bps=10., correlation_spike=.75,
                    volatility_multiple=2., shocks=[dict(kind="market", change=-.1)])
    opts = defaults | (options or {})
    for key, (low, high) in {"shrinkage": (0,1), "risk_free_rate": (-.99,1), "downside_target": (-.99,1),
                             "target_volatility": (0,5), "max_weight": (1e-8,1), "fee_bps": (0,9999),
                             "correlation_spike": (0,1), "volatility_multiple": (0,10)}.items():
        opts[key] = _number(opts[key])
        if opts[key] is None or not low <= opts[key] <= high:
            raise ValueError(f"{key} is outside its supported range")
    if not isinstance(opts["window"], int) or not MIN_OBS <= opts["window"] <= 5000:
        raise ValueError("Estimation window must be an integer between 20 and 5,000 observations")
    return opts


def analyze_risk(as_of, positions, marks, nav, *, classifications=(), disclosures=(),
                 actual_returns=None, factors=None, options=None):
    """All inputs are point-in-time records. Optionally supply actual_pnl, shocks, group_limits and execution in options."""
    day = _day(as_of)
    nav = _number(nav)
    opts = _options(options)
    pos = _positions(positions)
    ret = {d: _number(x) for d,x in (actual_returns or {}).items() if _day(d) <= day and x is not None}
    actual_dates = sorted(ret)[-opts["window"]:]
    pnl = opts.get("actual_pnl") or {}
    actual = _return_stats([ret[d] for d in actual_dates], actual_dates, None, opts,
                           [_number(pnl[d]) for d in actual_dates if pnl.get(d) is not None])
    factor_report, regimes = _factors(ret, factors, day, opts["window"])
    required = "A complete positive as-of NAV with every holding marked is required"
    report = dict(as_of=day, actual=actual, factors=factor_report, regimes=regimes,
                  allocation=_unavailable(required), risk=_unavailable(required), stress=_unavailable(required),
                  construction=_unavailable(required))
    if nav is None or nav <= 0 or any(p["value"] is None for p in pos.values()):
        return report
    weights = {k: p["value"]/nav for k, p in pos.items()}
    exposures, classes = _exposures(pos, classifications, disclosures, day)
    allocation, loadings = _allocation(pos, weights, exposures, classes)
    report["allocation"] = allocation
    report["stress"] = dict(price_shocks=_price_shocks(weights, loadings, nav, opts["shocks"]),
                            model_shocks=[], volatility_multiple=opts["volatility_multiple"], correlation_spike=opts["correlation_spike"])
    assets, dates, returns = _panel(marks or {}, pos, day, opts["window"])
    excluded = [a for a in pos if a not in assets]
    coverage = dict(window=opts["window"], observations=len(dates), first=dates[0] if dates else None,
                    last=dates[-1] if dates else None, minimum_observations=MIN_OBS, annualization=YEAR,
                    excluded_assets=excluded, excluded_weight=sum(weights[a] for a in excluded),
                    convention="Adjacent supplied session rows with fresh marks at both ends. Common observations; NAV weights retained. Cash assumed flat.",
                    shrinkage=opts["shrinkage"])
    if len(dates) < MIN_OBS:
        reason = f"At least {MIN_OBS} common observed returns required"
        report.update(risk=dict(**_unavailable(reason), **coverage), construction=_unavailable(reason))
        return report
    sample = np.atleast_2d(np.cov(returns, rowvar=False, ddof=1))*YEAR
    shrunk = (1-opts["shrinkage"])*sample + opts["shrinkage"]*np.diag(np.diag(sample))
    w = np.array([weights[a] for a in assets])
    risk = dict(status="available", **coverage, sample=_covariance_report(sample, assets, w, loadings),
                shrinkage_model=_covariance_report(shrunk, assets, w, loadings),
                current_basket=_return_stats(returns@w, dates, nav, opts))
    report["risk"] = risk
    report["stress"]["model_shocks"] = _model_shocks(shrunk, w, nav, opts)
    report["stress"]["model_excluded_weight"] = coverage["excluded_weight"]
    if excluded:
        report["construction"] = _unavailable("All held investments require comparable return history before estimating rebalances")
    else:
        report["construction"] = _construction(assets, returns.mean(axis=0)*YEAR, shrunk, w, loadings, pos, nav, day, opts)
        report["construction"].update(first=dates[0], last=dates[-1], observations=len(dates))
    return report
