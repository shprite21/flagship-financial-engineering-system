"""Scalar control for the fixed artificial tape. No imports from the calculation engine."""
from collections import defaultdict
from math import floor, fsum, isfinite, isnan, sqrt
from statistics import stdev


def require(condition, message):
    if not condition:
        raise ValueError(f"Synthetic control mismatch: {message}")


def check(feed, result, ledger, stress):
    """Reconstruct all targets, the lagged close proxy and the raw cash book from individual fills."""
    errors = {"weights_and_rates": 0., "money": 0.}

    def near(actual, expected, field, money=False):
        category = "money" if money else "weights_and_rates"
        error = abs(float(actual) - expected)
        require(isfinite(error) and error <= (1e-7 if money else 1e-10), field)
        errors[category] = max(errors[category], error)

    symbols = sorted({b.symbol for b in feed.bars})
    tape = {(b.session, b.symbol): b for b in feed.bars}
    prices = defaultdict(list)
    returns = defaultdict(list)
    lagged, bases = [], []
    proxy = result.backtest
    signal, = result.signals.values()
    previous = dict.fromkeys(symbols, 0.)
    drifted = dict(previous)
    proxy_equity = 100000.
    rate = .003 if stress else .001
    slip = .0015 if stress else .0005
    for i, session in enumerate(feed.sessions):
        active = {}
        for j, s in enumerate(symbols):
            factor = 2 if (j == 0 and i >= 178 or j == 1 and i >= 188) else 1
            p = prices[s]
            p.append(tape[session.date, s].close * factor)
            returns[s].append(p[i] / p[i-1] - 1 if i else 0.)
            if i < 147:
                require(isnan(signal.scores[s].iat[i]) and not signal.weights[s].iat[i], "early signal")
                continue
            endpoints = p[i-147:i-20:21]
            count = sum(b > a for a, b in zip(endpoints, endpoints[1:]))
            eligible = count >= 4 and endpoints[-1] > endpoints[0]
            sigma = stdev(returns[s][-63:])
            require(count == signal.scores[s].iat[i] and eligible == signal.weights[s].iat[i], "eligibility")
            near(result.features["sample_volatility"][s].iat[i], sigma, "sigma")
            near(result.features["skipped_block_total"][s].iat[i], endpoints[-1]/endpoints[0]-1, "total")
            if eligible and sigma > 0:
                active[s] = 1 / sigma
        denom = fsum(active.values())
        raw = {s: active.get(s, 0.)/denom if denom else 0. for s in symbols}
        bases.append({s: min(.2, raw[s]) for s in symbols})
        risk = result.features["risk"]
        if i >= 169:
            annual = sqrt(252) * stdev(lagged[-21:])
            scale = min(1., .10 / annual) if annual else 0.
            near(risk.annual_volatility.iat[i], annual, "risk")
        else:
            require(isnan(risk.annual_volatility.iat[i]), "early risk")
            scale = 0.
        if i >= 148:
            lagged.append(fsum(bases[i-1][s] * returns[s][-1] for s in symbols))
            near(risk.base_return.iat[i], lagged[-1], "lag")
        else:
            require(isnan(risk.base_return.iat[i]), "early lag")
        near(risk.scale.iat[i], scale, "scale")
        target = {s: bases[i][s] * scale for s in symbols}
        near(risk.target_cash.iat[i], 1 - fsum(target.values()), "residual")
        for s in symbols:
            if i >= 147:
                near(result.features["normalized"][s].iat[i], raw[s], "normalization")
                near(result.features["base"][s].iat[i], bases[i][s], "cap")
            near(result.weights[s].iat[i], target[s], "target")
            near(ledger["history"][i]["targets"][s], target[s], "account target")
            near(proxy.weights[s].iat[i], previous[s], "proxy lag")
        gross = fsum(previous[s] * returns[s][-1] for s in symbols)
        turnover = fsum(abs(previous[s] - drifted[s]) for s in symbols)
        net = gross - turnover * (rate + slip)
        near(proxy.turnover.iat[i], turnover, "turnover")
        near(proxy.costs.iat[i], rate*turnover, "commission")
        near(proxy.slippage.iat[i], slip*turnover, "slippage")
        near(proxy.returns.iat[i], net, "net")
        proxy_equity *= 1 + net
        near(proxy.equity_curve.iat[i], proxy_equity, "proxy equity", True)
        drifted = {s: previous[s] * (1 + returns[s][-1]) / (1 + net) for s in symbols}
        previous = target

    account = ledger["account"]
    orders = {o["id"]: o for o in account["orders"]}
    require(len(orders) == len(account["orders"]), "duplicate order")
    by_time = defaultdict(list)
    for fill in account["fills"]:
        by_time[fill["market_at"]].append(fill)
    cash = 100000.
    fees = 0.
    units, locks = defaultdict(int), defaultdict(int)
    basis = defaultdict(float)
    sales, income, seen = [], [], set()
    for i, session in enumerate(feed.sessions):
        day = ledger["history"][i]
        require(day["session"] == session.date and day["decision_at"] ==
                max(tape[session.date, s].received_at for s in symbols), "clock")
        if i == 178:
            units[symbols[0]] *= 2
        if i == 188:
            locks[symbols[1]] = units[symbols[1]]
            units[symbols[1]] *= 2
        if i == 191:
            income.append((194, units[symbols[3]] * 1.25))
        cash += fsum(x for t, x in sales if t == i)
        fills = by_time.pop(session.open, [])
        ordering = [(f["side"] == "BUY", f["symbol"]) for f in fills]
        require(ordering == sorted(set(ordering)), "sell priority or duplicate")
        for f in fills:
            key, s, n = f["order_id"], f["symbol"], f["quantity"]
            require(key in orders and key not in seen and i >= 170, "wrong order or early fill")
            seen.add(key)
            o = orders[key]
            buy = f["side"] == "BUY"
            prior = feed.sessions[i-1]
            require(f["decision_at"] == o["decision_at"] == ledger["history"][i-1]["decision_at"]
                    and prior.close == o["data_end"] and o["eligible_session"] == session.date
                    and f["decision_at"] < session.open and f["received_at"] == day["decision_at"]
                    and f["source"] == "q_simulated" and not f["broker_verified"], "fill clock")
            require(s == o["symbol"] and o["side"] == f["side"] and type(n) is int
                    and 0 < n <= floor(tape[prior.date, s].volume / 100)
                    and n + o["remaining"] == o["quantity"], "quantity or capacity")
            px = tape[session.date, s].open * (1 + (slip if buy else -slip))
            fee = n * px * rate
            near(f["price"], px, "price", True)
            near(f["fee"], fee, "fee", True)
            fees += fee
            if buy:
                cash -= n * px + fee
                require(cash >= -1e-8, "unsettled cash used")
                basis[s] += n * px + fee
                units[s] += n
            else:
                require(n <= units[s] - locks[s], "locked or uncovered sale")
                retired = n * basis[s] / units[s]
                near(f["realized_pnl"], n*px - fee - retired, "realized", True)
                basis[s] -= retired
                units[s] -= n
                sales.append((i+2, n*px - fee))
        cash += fsum(x for t, x in income if t == i)
        outstanding = fsum(x for t, x in sales if t > i)
        accrued = fsum(x for t, x in income if t > i)
        near(day["settled_cash"], cash, "cash", True)
        near(day["unsettled"], outstanding, "unsettled", True)
        near(day["receivables"], accrued, "income", True)
        holdings = fsum(units[s] * tape[session.date, s].close for s in symbols)
        near(day["nav"], holdings + cash + outstanding + accrued, "NAV", True)
        for s in symbols:
            require(day["units"].get(s, 0) == units[s] and day["locked"].get(s, 0) == locks[s], "inventory")
    require(not by_time and len(seen) == len(account["fills"]), "unmatched fills")
    near(account["fees"], fees, "cumulative fees", True)
    for s in symbols:
        near(account["positions"].get(s, {}).get("cost", 0), basis[s], "final basis", True)
    return dict(sessions=len(feed.sessions), target_cells=len(feed.sessions)*len(symbols),
                fills=len(seen), orders=len(orders), maximum_absolute_errors=errors)
