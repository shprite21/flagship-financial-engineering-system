"""Point-in-time inputs for a five-minute constituent price attribution."""
from datetime import timedelta

from pydantic import Field, model_validator

from data.index_chain import Identifier, Instant, Price, Record

WINDOW = timedelta(minutes=5)
INTERVAL = timedelta(seconds=30)


class Print(Record):
    sequence: int = Field(ge=1, le=20)
    event: Instant
    received: Instant
    price: Price
    quantity: int = Field(gt=0, le=10**8)


class Member(Record):
    symbol: Identifier
    sector: Identifier
    valid_from: Instant
    valid_until: Instant
    known: Instant
    float_shares: int = Field(gt=0, le=10**12)
    start_price: Price
    cash_per_share: float = Field(ge=0, le=10**5)
    prints: tuple[Print, ...] = Field(max_length=20)


class Universe(Record):
    cutoff: Instant
    index_start: Price
    index_end: Price
    members: tuple[Member, ...] = Field(min_length=50, max_length=50)

    @model_validator(mode="after")
    def aligned(self):
        first = self.cutoff - WINDOW
        if len({m.symbol for m in self.members}) != len(self.members):
            raise ValueError("Duplicate member")
        for m in self.members:
            if m.known > first or not m.valid_from <= first < self.cutoff < m.valid_until:
                raise ValueError("Unknown or changing membership, sector or weight")
            previous = 0
            for p in m.prints:
                slot = self.cutoff - 2*WINDOW + p.sequence*INTERVAL
                if (p.sequence <= previous or p.event != slot-timedelta(seconds=1)
                        or not p.event <= p.received <= self.cutoff):
                    raise ValueError("Trade outside the observation clock")
                if p.sequence <= 10 and p.received > first:
                    raise ValueError("Prior trade unavailable at window start")
                if p.sequence == 10 and p.price != m.start_price:
                    raise ValueError("Opening weight price mismatch")
                previous = p.sequence
        return self
