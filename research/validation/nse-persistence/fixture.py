"""Artificial clock, prices, volumes and actions. No market calendar or stored data is consulted."""
from datetime import datetime, timedelta, timezone

from paper.models import Action, Bar, Feed, Session
from paper.persistence import PROVIDER
from research.persistence import PROTOCOL, ROSTER


def tape() -> tuple[Feed, list[Session]]:
    # Every calendar day is an eligible fictional session, including weekends.
    start = datetime(2020, 1, 1, 4, tzinfo=timezone.utc)
    sessions, bars = [], []
    closes = [10000 + 2000*j for j in range(len(ROSTER))]
    for i in range(235):
        opening = start + timedelta(days=i)
        close = opening + timedelta(hours=6)
        session = Session(date=opening.date().isoformat(), open=opening.isoformat(), close=close.isoformat(),
                          settlement=(opening + timedelta(days=2, minutes=-30)).isoformat())
        sessions.append(session)
        for j, symbol in enumerate(ROSTER):
            # Integer ticks. Six rising names, two falling, one flat and one reversal.
            drift = 24 if j < 6 else (-24 if j < 8 or i < 130 else 32)
            if i >= 175 and j in (1, 2, 4):
                drift = -70
            swing = (115 if i % 2 else -115) if i < 185 else (20 if i % 2 else -20)
            bp = 0 if j == 8 else drift + swing + ((31*i + 7*j) % 17 - 8) * j
            prior = closes[j]
            closes[j] = (prior * (10000 + bp) + 5000) // 10000
            divisor = 200 if (j == 0 and i >= 178 or j == 1 and i >= 188) else 100
            op, last = (prior + (0 if j == 8 else (i+j) % 9 - 4)) / divisor, closes[j] / divisor
            capacity = 0 if (i, j) == (169, 2) else (1500 if j == 0 else 80000)
            bars.append(Bar(symbol=symbol, session=session.date, start=session.open, end=session.close,
                            received_at=(close + timedelta(seconds=j+1)).isoformat(),
                            open=op, close=last, high=max(op, last), low=min(op, last), volume=capacity))
    actions = [
        Action(id="artificial-split", symbol=ROSTER[0], effective_at=sessions[178].open, kind="split", amount=2),
        Action(id="artificial-grant", symbol=ROSTER[1], effective_at=sessions[188].open, kind="bonus", amount=1),
        Action(id="artificial-income", symbol=ROSTER[3], effective_at=sessions[191].open,
               kind="dividend", amount=1.25, pay_at=sessions[194].close),
    ]
    return Feed(provider=PROVIDER, market="IN", interval="1d", price_basis="raw",
                source="Synthetic mechanism test only. No actual trading dates, prices or corporate actions.",
                calendar_version="artificial-every-day-v1", rules_version=PROTOCOL,
                generated_at=bars[-1].received_at, actions_complete_through=sessions[-1].close,
                sessions=sessions, bars=bars, actions=actions), sessions
