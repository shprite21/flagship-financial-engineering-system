"""Exercise the registered cash strategy on an explicit offline daily tape through paper accounting."""
from collections import defaultdict
from datetime import timedelta

import pandas as pd

from data.models import MarketDataBundle
from evidence.storage import digest
from paper import accounting as accounts
from paper.models import Deployment, Feed, Session, StrategySpec, utc
from research.persistence import PROTOCOL, ROSTER, registered_pipeline

PROVIDER = "synthetic-persistence-v1"
ACCOUNT = "0" * 32 + ":0"


def inputs(feed: Feed, calendar: list[Session]):
    """Require a separately supplied eligible session axis, clock order and complete raw bars."""
    feed = Feed.model_validate(feed.model_dump())
    if (feed.provider != PROVIDER or feed.market != "IN" or feed.interval != "1d"
            or feed.rules_version != PROTOCOL or feed.calendar_version != "artificial-every-day-v1"
            or tuple(feed.sessions) != tuple(calendar) or feed.opening_quotes
            or utc(feed.actions_complete_through) < utc(calendar[-1].close)
            or utc(feed.actions_complete_through) > utc(feed.generated_at)
            or any(s.date != utc(s.open).date().isoformat() or s.date != utc(s.close).date().isoformat()
                   for s in calendar)
            or any(utc(a.open) + timedelta(days=1) != utc(b.open) or utc(a.close) >= utc(b.open)
                   for a, b in zip(calendar, calendar[1:]))):
        raise ValueError("Require the explicit synthetic daily calendar and action coverage")
    bars, actions = defaultdict(dict), defaultdict(list)
    openings = {s.open for s in calendar}
    for event in feed.actions:
        if (event.symbol not in ROSTER or event.effective_at not in openings
                or event.kind == "dividend" and not event.pay_at
                or event.kind == "bonus_release" and event.account_ref != ACCOUNT):
            raise ValueError("Unresolved corporate action")
        batch = actions[event.effective_at]
        if any(a.symbol == event.symbol and a.kind == event.kind for a in batch):
            raise ValueError("Ambiguous corporate action")
        batch.append(event)
    priority = {"bonus_release": 0, "split": 1, "dividend": 2, "bonus": 3}
    for batch in actions.values():
        batch.sort(key=lambda a: (priority[a.kind], a.symbol))
    for bar in feed.bars:
        if bar.symbol not in ROSTER or not bar.volume.is_integer() or utc(bar.received_at) > utc(feed.generated_at):
            raise ValueError("Ineligible or unavailable bar")
        bars[bar.session][bar.symbol] = bar
    factors = dict.fromkeys(ROSTER, 1.)
    adjusted, clocks = [], []
    for i, session in enumerate(calendar):
        group = bars[session.date]
        if set(group) != set(ROSTER):
            raise ValueError("Incomplete session")
        receipt = max((b.received_at for b in group.values()), key=utc)
        if i + 1 < len(calendar) and utc(receipt) >= utc(calendar[i+1].open):
            raise ValueError("Decision unavailable before next opening")
        clocks.append(receipt)
        # The synthetic unit events are known at the specified opening. Forward adjustment
        # keeps earlier features unchanged. Only the account receives any dividend cash.
        for event in actions[session.open]:
            factors[event.symbol] *= event.unit_factor
        adjusted.append({s: group[s].close * factors[s] for s in ROSTER})
    index = pd.DatetimeIndex([s.close for s in calendar])
    prices = pd.DataFrame(adjusted, index=index)
    bundle = MarketDataBundle(
        ohlcv={s: prices[[s]].rename(columns={s: "Close"}) for s in ROSTER},
        metadata={"eligible_closes": index, "basis": "causal-unit-adjusted", "protocol": PROTOCOL})
    return bundle, bars, actions, clocks


def replay_daily(feed: Feed, calendar: list[Session], *, stress: bool = False):
    """Model next-open whole-share events and retain a distinct lagged fractional proxy."""
    bundle, bars, actions, clocks = inputs(feed, calendar)
    pipeline = registered_pipeline(stress=stress)
    result = pipeline.run(bundle)
    cfg = Deployment(name="Synthetic persistence check", market="IN", currency="INR", provider=PROVIDER,
                     universe=list(ROSTER), capital=pipeline.backtest_config.initial_capital,
                     strategies=[StrategySpec(name="Persistence", adapter="research", reference=PROTOCOL)],
                     commission_bps=pipeline.backtest_config.transaction_cost_bps,
                     slippage_bps=pipeline.backtest_config.slippage_bps, participation=.01,
                     max_asset_weight=.20, max_gross=1., max_order_notional=100000, drawdown_limit=.15)
    account = accounts.account(cfg.capital)
    history = []
    halted = False
    for i, session in enumerate(calendar):
        group = bars[session.date]
        for event in actions[session.open]:
            accounts.corporate_action(account, event, group[event.symbol], ACCOUNT)
        account["marks"] = {s: group[s].open for s in ROSTER}
        pending_sells = {o["symbol"] for o in accounts.pending(account) if o["side"] == "SELL"}
        for s in sorted(ROSTER, key=lambda symbol: (symbol not in pending_sells, symbol)):
            volume = bars[calendar[i-1].date][s].volume if i else 0
            accounts.process_bar(account, group[s], volume, session, cfg, clocks[i], mark_close=False)
        account["marks"] = {s: group[s].close for s in ROSTER}
        accounts.settle(account, session.close)
        accounts.mark(account)
        if accounts.pending(account):
            raise ValueError("Unreconciled day order")
        if account["drawdown"] <= -cfg.drawdown_limit:
            halted = True
        weights = result.weights.iloc[i].to_dict()
        risk = result.features["risk"].iloc[i]
        if halted:
            reason = "drawdown_lock"
        elif i < 147:
            reason = "signal_warmup"
        elif not risk["scale"]:
            reason = "risk_unavailable"
        elif not any(weights.values()):
            reason = "cash"
        else:
            reason = "target"
        intents = []
        if i + 1 < len(calendar) and reason in ("target", "cash", "risk_unavailable"):
            intents = accounts.target_orders(account, weights, cfg)
            decision = digest(dict(protocol=PROTOCOL, stress=stress, close=session.close, receipt=clocks[i],
                                   weights=weights, intents=intents))
            if intents:
                accounts.submit(account, intents, cfg, clocks[i], session.close, calendar[i+1].date, decision)
        history.append(dict(session=session.date, decision_at=clocks[i], disposition=reason, targets=weights,
                            intents=intents, settled_cash=account["cash"], nav=account["nav"],
                            unsettled=sum(x["amount"] for x in account["unsettled"]),
                            receivables=sum(x["amount"] for x in account["receivables"]),
                            units={s: p["quantity"] for s, p in account["positions"].items()},
                            locked={s: p["locked_bonus"] for s, p in account["positions"].items()
                                    if p.get("locked_bonus")}))
    return result, dict(classification="synthetic-only", execution="disabled", stress=stress,
                        configuration=cfg.model_dump(), history=history, account=account)
