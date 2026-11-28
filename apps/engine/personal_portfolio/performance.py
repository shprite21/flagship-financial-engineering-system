"""Personal account performance from dated ledger valuations and external flows."""

from collections import defaultdict
from datetime import date, timedelta
from math import expm1, isfinite, log, log1p, prod, sqrt

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from analytics.metrics import sharpe_ratio, sortino_ratio
from .account import active_records


def number(value):
    return float(value) if value is not None else None


def _finite(value):
    return float(value) if value is not None and isfinite(value) else None


def xirr(flows):
    """Find distinct roots on r > -1, after netting same-date investor cash flows."""
    by_date = defaultdict(float)
    for day, value in flows:
        by_date[date.fromisoformat(day)] += float(value)
    nonzero = sorted((day, v) for day, v in by_date.items() if v)
    if len(nonzero) < 2 or min(v for _, v in nonzero) >= 0 or max(v for _, v in nonzero) <= 0:
        return None, "XIRR needs net cash flows of opposite signs on distinct dates"
    years = np.array([(day-nonzero[0][0]).days/365 for day, _ in nonzero])
    cash = np.array([v for _, v in nonzero])
    # The NPV is a polynomial in exp(-log(1+r)/365) with integer day exponents.
    # Cauchy's bound for this polynomial and its reciprocal bounds all real roots.
    right = 365 * log1p(max(abs(cash[1:])) / abs(cash[0])) + 1
    left = -365 * log1p(max(abs(cash[:-1])) / abs(cash[-1])) - 1
    transitions = np.flatnonzero(np.signbit(cash[1:]) != np.signbit(cash[:-1]))
    if len(transitions) > 64:
        return None, "More than 64 external-flow sign changes; global root uniqueness unverified"

    def isolate(t, c):
        changes = np.flatnonzero(np.signbit(c[1:]) != np.signbit(c[:-1]))
        if not len(changes):
            return []
        def npv(x):
            scaled = c * np.exp(-x*(t - (t[0] if x >= 0 else t[-1])))
            return scaled.sum()/abs(scaled).sum()
        # Dividing the NPV by a positive exponential leaves its roots unchanged.
        # The derivative about a sign change has one fewer sign change. Its roots
        # partition the positive-scaled NPV into monotone intervals.
        critical = []
        if len(changes) > 1:
            pivot = changes[0]
            dc = -(t-t[pivot]) * c
            keep = dc != 0
            critical = isolate(t[keep], dc[keep]/max(abs(dc[keep])))
        bounds = [left, *critical, right]
        values = [npv(x) for x in bounds]
        roots = [x for x, y in zip(critical, values[1:-1]) if abs(y) <= 1e-13]
        for a,b,fa,fb in zip(bounds, bounds[1:], values, values[1:]):
            if fa*fb < 0 and not any(a == root or b == root for root in roots):
                roots.append(brentq(npv, a, b, xtol=1e-13))
        return sorted(roots)

    roots = isolate(years, cash/max(abs(cash)))
    if len(roots) != 1:
        return None, f"XIRR has {len(roots)} distinct admissible roots"
    if not -36.7 <= roots[0] <= 709:
        return None, "XIRR lies outside representable annual rates"
    return expm1(roots[0]), None


def _business(day):
    # Outside the checked exchange calendar, only weekends may be skipped.
    if day.year==2026:
        from .sync import _eligible
        return _eligible(day)
    return day.weekday()<5

def policy_levels(records,weights):
    """Daily constant-mix index, all components marked, no forward filling after a gap."""
    if not weights:return []
    if any(not isfinite(w) or w<=0 for w in weights.values()) or abs(sum(weights.values())-1)>1e-9:
        raise ValueError("Policy weights must be positive and sum to one")
    panel=defaultdict(dict)
    conventions={}
    for r in records:
        i=r.get('instrument')
        if r['kind']=='benchmark' and i in weights and r.get('published','')[:10]<=r['date']:
            if i in conventions and conventions[i]!=r.get('convention'): raise ValueError('Inconsistent policy component convention')
            conventions[i]=r.get('convention')
            level=number(r['price'])
            if i in panel[r['date']] and panel[r['date']][i]!=level:raise ValueError('Conflicting policy component levels')
            panel[r['date']][i]=level
    out=[]
    previous=None
    index=100.
    for d,p in sorted(panel.items()):
        if set(p)!=set(weights):
            if previous:break
            continue
        if previous:index*=sum(w*p[i]/previous[i] for i,w in weights.items())
        out.append(dict(kind='benchmark',date=d,account='Research',instrument='Policy blend',price=str(index),convention='policy'))
        previous=p
    return out

def equity_sleeve(timeline,records,benchmark,risk_free,downside_target):
    """Measured wrapper-level equity positions; investor cash moves at their sleeve boundary."""
    from .account import economic,availability,val,ZERO
    vintages=defaultdict(list)
    activities=defaultdict(list)
    for r in economic(records)[0]:
        if r['kind']=='classification': vintages[availability(r)].append(r)
        activities[r['date']].append(r)
    dated={}
    classes={}
    known=set()
    previous={}
    contributed=income=fees=ZERO
    inherited=False
    for dt,s in timeline.items():
        for r in vintages[dt]:
            i=r['instrument']
            if r['date']>=classes.get(i,('',''))[0]:classes[i]=(r['date'],r.get('asset_class','').casefold())
        for row in [*s['holdings'],*activities[dt]]:
            if row.get('wrapper','').casefold() in ('stock','equity'):known.add(row['instrument'])
        def included(i):return classes[i][1]=='equity' if i in classes else i in known
        # Reclassification of an investment already held establishes a new closing base.
        reset=any(was!=included(i) for i,was in previous.items())
        holdings=[h for h in s['holdings'] if included(h['instrument'])]
        previous={h['instrument']:included(h['instrument']) for h in s['holdings']}
        if reset:
            dated.clear()
            contributed=income=fees=ZERO
        flow=ZERO
        opened=reset
        for r in activities[dt]:
            if not included(r.get('instrument')):continue
            k=r.get('side',r['kind'])
            amt=val(r,'amount',val(r,'price')*val(r,'quantity'))
            costs=val(r,'fees')+val(r,'taxes')
            if k in ('buy','sell'):
                flow+=amt*(1 if k=='buy' else -1)+costs
                fees+=costs
            elif k in ('dividend','interest','coupon'):
                flow-=amt-costs;income+=amt;fees+=costs
            elif k in ('fee','tax'):
                flow+=amt;fees+=amt
            elif k in ('opening','maturity'):opened=True
        if reset:flow=ZERO
        contributed+=flow
        worth=sum((h['value'] for h in holdings),ZERO) if all(h['value'] is not None for h in holdings) else None
        basis=sum((h['basis'] for h in holdings),ZERO) if all(h['basis'] is not None for h in holdings) else None
        unrealised=worth-basis if worth is not None and basis is not None else None
        inherited=inherited or opened
        lifetime=worth-contributed if worth is not None and not inherited else None
        dated[dt]=dict(nav=worth,holdings=holdings,flow=flow,invested=basis,contributions=contributed,stale=sum(h['mark_date']!=dt for h in holdings),
                       pnl=lifetime,realised=lifetime-income+fees-unrealised if lifetime is not None and unrealised is not None else None,
                       unrealised=unrealised,income=income,costs=fees,opening=opened,issues=s['issues'])
    controls=[r for r in records if r['kind'] in ('benchmark','session')]
    controls.extend(dict(kind='opening',date=dt) for dt,s in dated.items() if s['opening'])
    result=analyze_performance(dated,controls,benchmark,risk_free,downside_target)
    result['conventions']['scope']='Direct stock and point-in-time equity-classified wrappers. Purchases and instrument costs fund the sleeve; sales and income leave it. A classification change on existing units starts a new closing base. Mixed or unclassified funds and account-level fees are excluded.'
    return result


def _adjacent(previous, current):
    a,b = date.fromisoformat(previous),date.fromisoformat(current)
    if not _business(b) or (b-a).days > 14:
        return False
    return not any(_business(a+timedelta(days=k)) for k in range(1,(b-a).days))


def _benchmark(rows, records, name, baseline, seed, index_start):
    source = [r for r in records if r["kind"] == "benchmark"]
    selected = [r for r in source if r["instrument"] == name]
    conventions = {r.get("convention") for r in selected}
    result = dict(name=name, available=False, convention=next(iter(conventions)) if len(conventions)==1 else None,
                  available_series=sorted({r["instrument"] for r in source}), reason=None,
                  timing="External cash trades fractional units at the same dated close or the next eligible close after a market holiday; pending cash is included.")
    if not selected:
        result["reason"] = "Import a verified dated series and identify its return convention"
        return result
    if not conventions <= {"price", "TRI", "policy"} or len(conventions) != 1:
        result["reason"] = "Benchmark has inconsistent or unspecified return conventions"
        return result
    if name in {"NIFTY 50 TRI","NIFTY 500 TRI"} and conventions != {"TRI"}:
        result["reason"] = "The selected NIFTY TRI requires total-return levels"
        return result
    if not baseline:
        result["reason"] = "No supported starting account valuation"
        return result
    levels = {}
    for r in selected:
        if r.get("published", "")[:10] > r["date"]:
            continue
        level = number(r.get("price"))
        if level is None or not isfinite(level) or level <= 0 or (r["date"] in levels and levels[r["date"]] != level):
            result["reason"] = "Conflicting or invalid benchmark level"
            return result
        levels[r["date"]] = level
    units = pending = 0.
    anchor = last = due = None
    for row in rows:
        day = row["date"]
        if day < baseline:
            continue
        flow = seed if day == baseline and seed is not None else row["flow"]
        pending += flow
        close = levels.get(day)
        if due and day > due:
            result["reason"] = "Missing eligible benchmark close after a non-trading-day flow"
            break
        if close is not None:
            if anchor is None and index_start and day >= index_start:
                anchor = close
            if units + pending/close < -1e-10:
                result["reason"] = "Withdrawal exceeds the cash-flow-matched benchmark balance"
                break
            units += pending/close
            pending = 0.
            due = None
            last = close
        elif _business(date.fromisoformat(day)):
            if flow or pending or (day == baseline and anchor is None):
                result["reason"] = "Benchmark lacks a same-session close for the opening balance or an external flow"
                break
            continue
        elif flow and due is None:
            next_day = date.fromisoformat(day)+timedelta(days=1)
            while not _business(next_day):
                next_day += timedelta(days=1)
            due = next_day.isoformat()
        if last is not None and anchor is not None:
            row["benchmark_index"] = 100 * last / anchor
        if last is not None or (not units and pending >= 0):
            row["benchmark_wealth"] = units * (last or 0.) + pending
    result["available"] = any(r["benchmark_wealth"] is not None for r in rows)
    if not result["available"] and result["reason"] is None:
        result["reason"] = "Selected benchmark has no usable levels in this interval"
    return result


def analyze_performance(timeline, records, benchmark="NIFTY 50 TRI", risk_free=0., downside_target=0.):
    days = sorted(timeline)
    start, end = days[0] if days else None, days[-1] if days else None
    records = active_records(records, end) if end else []
    if not isfinite(risk_free) or not isfinite(downside_target):
        raise ValueError("Specify finite annual risk-free and downside rates")
    metrics, details, rows = {}, {}, []
    def report(name, value, first, n, reason=None):
        value = _finite(value)
        metrics[name] = value
        details[name] = dict(start=first, end=end, observations=n, reason=(reason or "Insufficient valuation history") if value is None else None)

    opening_days = {r["date"] for r in records if r["kind"] in {"opening", "opening_cash"}}
    # A later opening establishes additional capital of unknown provenance.
    # Only returns after the final opening can be linked for the combined account.
    final_opening = max(opening_days, default=None)
    base_day = prev_day = None
    base_seed = None
    started = False
    delayed_start = False
    stopped = None
    prev_nav = 0.
    wealth = peak = 1.
    drawdown = 0.
    periods = 0
    pending_flows, trailing = [], []
    for day in days:
        snap = timeline[day]
        nav, flow = number(snap.get("nav")), float(snap.get("flow", 0))
        stale = int(snap.get("stale", 0))
        row = dict(date=day, portfolio_wealth=nav, benchmark_wealth=None, portfolio_index=None,
                   benchmark_index=None, flow=flow, daily_return=None, period_return=None,
                   rolling_21=None, rolling_63=None, stale_marks=stale)
        rows.append(row)
        if final_opening and day < final_opening:
            continue
        started = started or bool(flow or nav or snap.get("holdings") or snap.get("opening"))
        if not started or stopped:
            continue
        if flow:
            pending_flows.append((day,flow))
        if snap.get("issues"):
            stopped = "Ledger exceptions prevent a supported account return"
            continue
        if nav is None or stale:
            if not base_day:
                delayed_start = True
            continue
        if base_day is None:
            base_day = day
            if snap.get("opening") or delayed_start or not flow:
                # Begin after the closing valuation, excluding all earlier unknown P&L.
                if nav <= 0:
                    base_day = None
                    continue
                base_seed = nav
                prev_day, prev_nav = day, nav
                pending_flows.clear()
                row["portfolio_index"] = 100.
                continue
        total_flow = sum(f for _,f in pending_flows)
        if prev_day is None or all(d == day for d,_ in pending_flows):
            weighted_flow = total_flow
        else:
            span = (date.fromisoformat(day)-date.fromisoformat(prev_day)).days
            weighted_flow = sum(f*((date.fromisoformat(day)-date.fromisoformat(d)).days+1)/span for d,f in pending_flows)
        capital = prev_nav + weighted_flow
        if capital <= 0 or nav < 0:
            stopped = "Nonpositive invested-capital denominator or negative NAV in a return subperiod"
            continue
        period_return = (nav-prev_nav-total_flow)/capital
        if period_return < -1:
            stopped = "Subperiod loss exceeds the supported long-only wealth base"
            continue
        if prev_day is None or _adjacent(prev_day, day):
            row["daily_return"] = period_return
            trailing.append((day,period_return))
            for window in (21,63):
                if len(trailing) >= window:
                    row[f"rolling_{window}"] = prod(1+x for _,x in trailing[-window:])-1
        else:
            trailing.clear()
        wealth *= 1 + period_return
        peak = max(peak, wealth)
        drawdown = min(drawdown, wealth/peak-1)
        row.update(period_return=period_return, portfolio_index=100*wealth)
        periods += 1
        prev_day, prev_nav = day, nav
        pending_flows.clear()

    last = timeline[end] if end else {}
    coverage = stopped or ("Ending NAV requires complete current marks" if prev_day != end else None)
    linked = bool(periods and not coverage)
    for name,value in (("twr",wealth-1),("max_drawdown",drawdown)):
        report(name, value if linked else None, base_day, periods, coverage)
    years = (date.fromisoformat(end)-date.fromisoformat(base_day)).days/365 if base_day and end else 0.
    cagr = None
    if linked and years > 0:
        exponent = log(wealth)/years if wealth > 0 else None
        cagr = -1. if exponent is None else expm1(exponent) if exponent < 709 else None
    report("cagr",cagr,base_day,periods,coverage or "Requires positive elapsed time and finite annual growth")
    report("calmar",cagr/abs(drawdown) if cagr is not None and drawdown < 0 else None,base_day,periods,coverage or "Requires CAGR and a nonzero drawdown")
    investor_flows = [(r["date"], -r["flow"]) for r in rows if r["flow"]]
    comparison_seed = None
    money_start = investor_flows[0][0] if investor_flows else None
    if final_opening or last.get("opening"):
        comparison_seed = base_seed
        money_start = base_day
        investor_flows = ([(base_day,-base_seed)]+[(d,f) for d,f in investor_flows if d > base_day]
                          if base_day and base_seed is not None else [])
    ending_nav = number(last.get("nav"))
    if ending_nav is None or ending_nav < 0 or last.get("stale") or last.get("issues"):
        irr, irr_reason = None,"XIRR requires a complete, current ending valuation and resolved ledger"
    else:
        irr, irr_reason = xirr([*investor_flows,(end,ending_nav)])
    report("xirr",irr,money_start,len({d for d,_ in investor_flows}|({end} if end else set())),irr_reason)
    ret = pd.Series([r for _,r in trailing], dtype=float)
    ret_start = trailing[0][0] if trailing else None
    can_annualize = len(ret) >= 2 and not coverage
    for name, value in (
        ("volatility", float(ret.std(ddof=1))*sqrt(252) if can_annualize else None),
        ("sharpe", sharpe_ratio(ret,risk_free) if can_annualize else None),
        ("sortino", sortino_ratio(ret,downside_target) if can_annualize else None)
    ):
        report(name,value,ret_start,len(ret),coverage or "Requires contiguous daily returns and a defined denominator")
    for name,field in {"net_contributions":"contributions","invested_cost":"invested","realised_pnl":"realised",
                       "unrealised_pnl":"unrealised","income":"income","costs":"costs","investment_pnl":"pnl"}.items():
        report(name,number(last.get(field)),start,len(days),"Incomplete cost basis, valuation or inception history")
    comparison = _benchmark(rows, records, benchmark, money_start, comparison_seed, base_day)
    return dict(series=rows,metrics=metrics,details=details,benchmark=comparison,
                conventions=dict(risk_free_annual=risk_free,downside_target_annual=downside_target,annualization=252,
                    timing="Linked end-of-day valuations, external flows at start of flow day. Intervening flows between priced endpoints use calendar-day Modified Dietz weights.",
                    daily="Annualized volatility, Sharpe, Sortino and rolling returns use the final contiguous observed daily run. NSE calendar for 2026; otherwise weekend-only adjacency, unverified holiday gaps break the run.",
                    opening="Start at the first funded valuation or closing NAV after the latest opening or initial missing marks. Opening capital seeds the subperiod comparator.",
                    xirr="Investor signs, actual days/365, all distinct roots checked up to 64 sign changes.",
                    drawdown="Signed peak-to-trough decline of the flow-adjusted wealth index at supported valuations."))
