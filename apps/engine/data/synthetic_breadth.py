"""Matched fictional index moves. Symbols, floats, dividends and trades are invented."""
from datetime import timedelta
from math import fsum
from typing import Literal

from data.index_members import INTERVAL, WINDOW, Member, Print, Universe

Shape = Literal["broad", "concentrated"]
SECTORS = ("FINANCE", "TECH", "INDUSTRY", "ENERGY", "CONSUMER")
WEIGHTS = (1000, 850, 750, 650, 550, 450, 400, 310) + (120,)*42


def moves(shape: Shape):
    if shape not in ("broad", "concentrated"):
        raise ValueError("Unknown experiment")
    count = 42 if shape == "broad" else 8
    # Add dispersion within each group while preserving a 50 bp cap-weighted gain.
    raw = [((i*17 % 13)-6)*.00018 + (0 if i<count else -.004) for i in range(50)]
    lift = (50-fsum(w*r for w, r in zip(WEIGHTS, raw)))/sum(WEIGHTS[:count])
    return [r+lift if i<count else r for i, r in enumerate(raw)]


def generate(cutoff, index_end, shape: Shape, late: bool):
    start = cutoff - WINDOW
    members = []
    for i, (bp, change) in enumerate(zip(WEIGHTS, moves(shape), strict=True)):
        opening = (100, 200, 400, 500, 800, 1000, 1250, 2500)[i%8]
        trades = []
        for j in range(1,21):
            event = cutoff-2*WINDOW + j*INTERVAL-timedelta(seconds=1)
            received = event + timedelta(milliseconds=40+i)
            if late and i == 0 and j == 20:
                received = cutoff+timedelta(seconds=2)
            if received > (start if j<=10 else cutoff):
                continue
            step = j-10
            noise = ((i*7+j*3)%9-4)*.00027 if j%10 else 0
            level = opening*(1+noise+max(0, step)*change/10)
            trades.append(Print(sequence=j, event=event, received=received, price=level,
                                quantity=50 + (i*23+j*19)%140 + (i%7)*12*int(j>10)))
        members.append(Member(symbol=f"SIM-{i+1:02}", sector=SECTORS[i%len(SECTORS)],
                              valid_from=start-timedelta(days=5), valid_until=cutoff+timedelta(days=7),
                              known=start-timedelta(minutes=30), start_price=opening,
                              float_shares=bp*100000//opening, cash_per_share=.5 if i==3 else 0.,
                              prints=tuple(trades)))
    return Universe(cutoff=cutoff, index_start=index_end/1.005, index_end=index_end, members=tuple(members))
