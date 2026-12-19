"""Single-expiry index chain transport and point-in-time identity checks."""
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol

from pydantic import AwareDatetime, AfterValidator, BaseModel, ConfigDict, Field, model_validator

from evidence.storage import digest


def require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("UTC required")
    return value


Instant = Annotated[AwareDatetime, AfterValidator(require_utc)]
Count = Annotated[int, Field(ge=0, le=10**12)]
Price = Annotated[float, Field(gt=0, le=10**7)]
Identifier = Annotated[str, Field(pattern=r"^[A-Z0-9._:-]{1,72}$")]
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Cycle = Literal["weekly", "monthly"]
Scenario = Literal["fresh", "stale", "partial", "crossed", "recovered"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, strict=True)


class Instrument(Record):
    contract: Identifier
    symbol: Identifier
    parent: Literal["NIFTY50"]
    segment: Literal["NSE-FO"]
    style: Literal["European"]
    settlement: Literal["cash"]
    currency: Literal["INR"]
    side: Literal["CE", "PE"]
    strike: Price
    lot: int = Field(gt=0, le=10**6)
    multiplier: int = Field(gt=0, le=10**6)
    tick: Price
    expiry: Instant
    last_trade: Instant
    valid_from: Instant
    valid_until: Instant
    known_from: Instant
    known_until: Instant | None = None
    source_sha256: Digest

    def version(self):
        return digest(self.model_dump(mode="json"))


class Observation(Record):
    event: Instant
    received: Instant
    sequence: Count


class Reference(Observation):
    symbol: Identifier
    value: Price


class Quote(Observation):
    symbol: Identifier
    instrument_version: Digest
    bid: Price | None
    ask: Price | None
    bid_size: Count | None
    ask_size: Count | None
    last: Price | None
    traded: Instant | None
    volume: Count | None
    oi: Count | None
    prior_oi: Count | None
    provider_iv: float | None = Field(default=None, ge=0, le=10)


class Capture(Record):
    schema_version: Literal[1]
    provider: Literal["synthetic-v1"]
    rights: Literal["synthetic-local-export"]
    underlying: Literal["NIFTY50"]
    cycle: Cycle
    scenario: Scenario
    expiry: Instant
    cutoff: Instant
    session: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    spot: Reference
    vix: Reference
    future: Reference
    future_expiry: Instant
    rate: float = Field(ge=-.2, le=1)
    dividend: float = Field(ge=-.2, le=1)
    contracts: tuple[Instrument, ...] = Field(min_length=2, max_length=500)
    quotes: tuple[Quote, ...] = Field(max_length=500)

    @model_validator(mode="after")
    def point_in_time(self):
        if self.session != (self.cutoff + timedelta(hours=5, minutes=30)).date().isoformat():
            raise ValueError("Wrong exchange session")
        if self.cutoff >= min(self.expiry, self.future_expiry):
            raise ValueError("Expired reference or chain")
        if (self.spot.symbol, self.vix.symbol, self.future.symbol) != (
                "SIM:NIFTY50", "SIM:INDIAVIX", "SIM:NIFTY-FUT"):
            raise ValueError("Reference identity differs")
        symbols = {item.symbol: item for item in self.contracts}
        if (len(symbols) != len(self.contracts)
                or len({c.contract for c in self.contracts}) != len(symbols)
                or len({(c.strike, c.side) for c in self.contracts}) != len(symbols)
                or len({c.strike for c in self.contracts}) * 2 != len(symbols)):
            raise ValueError("Ambiguous contract or incomplete master")
        for item in self.contracts:
            if (item.expiry != self.expiry or not item.valid_from <= self.cutoff < item.valid_until
                    or not item.known_from <= self.cutoff < item.last_trade <= self.expiry
                    or item.known_until is not None and self.cutoff >= item.known_until):
                raise ValueError("Contract unavailable at cutoff")
        if len({q.symbol for q in self.quotes}) != len(self.quotes):
            raise ValueError("Duplicate quote")
        observations = (self.spot, self.vix, self.future, *self.quotes)
        if len({row.sequence for row in observations}) != len(observations):
            raise ValueError("Duplicate source sequence")
        for row in observations:
            if not row.event <= row.received <= self.cutoff:
                raise ValueError("Future or reversed observation clock")
        for q in self.quotes:
            item = symbols.get(q.symbol)
            if (item is None or q.instrument_version != item.version()
                    or q.event < item.valid_from or q.received < item.known_from):
                raise ValueError("Quote outside instrument version")
            if (q.traded is None) != (q.last is None) or (
                    q.traded is not None and not item.valid_from <= q.traded <= q.event):
                raise ValueError("Invalid last trade clock")
        return self


class ChainSource(Protocol):
    def snapshot(self, cycle: Cycle, scenario: Scenario) -> Capture: ...
