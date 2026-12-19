"""FYERS V3 chain discovery contract. This adapter has no transport or credentials."""
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from data.fyers_policy import REVIEWED, TERMS, RESTRICTION
from data.index_chain import Cycle, Record
from data.synthetic_chain import EXPIRIES

Span = Annotated[int, Field(ge=1, le=50)]
ExpiryId = Annotated[str, Field(pattern=r"^[1-9][0-9]{8,12}$")]


class Advertised(Record):
    date: str = Field(pattern=r"^[0-9]{2}-[0-9]{2}-[0-9]{4}$")
    expiry: ExpiryId | Annotated[int, Field(ge=10**8, lt=10**13)]


_expiries = TypeAdapter(Annotated[list[Advertised], Field(min_length=1, max_length=100)])


class Query(Record):
    symbol: Literal["NSE:NIFTY50-INDEX"] = "NSE:NIFTY50-INDEX"
    timestamp: ExpiryId | Literal[""]
    strikecount: Span
    greeks: Literal[1] = 1


def discovery(strikes: int) -> Query:
    return Query(timestamp="", strikecount=strikes)


def select_expiry(request: Query, expiry_data: object, day: str) -> Query:
    """Resolve an advertised date to its opaque ID. Never derive it from a calendar."""
    advertised = _expiries.validate_python(expiry_data, strict=True)
    ids = {}
    for row in advertised:
        datetime.strptime(row.date, "%d-%m-%Y")
        key = str(row.expiry)
        if row.date in ids or key in ids.values():
            raise ValueError("Ambiguous provider expiry")
        ids[row.date] = key
    if day not in ids:
        raise ValueError("Expiry absent from discovery")
    return Query(timestamp=ids[day], strikecount=request.strikecount)


class Preview(Record):
    cycle: Cycle
    strikes: Span


class Plan(Record):
    provider: Literal["fyers"] = "fyers"
    usage: Literal["restricted"] = "restricted"
    reviewed: str = REVIEWED
    terms: str = TERMS
    reason: str = RESTRICTION
    account: Literal["unverified"] = "unverified"
    plan: Literal["unverified"] = "unverified"
    evidence: Literal["synthetic-v1"] = "synthetic-v1"
    execution: Literal["disabled"] = "disabled"
    network_requests: Literal[0] = 0
    method: Literal["GET"] = "GET"
    endpoint: Literal["/data/options-chain-v3"] = "/data/options-chain-v3"
    nearest: Query
    selected: Query
    expiry_date: str
    requested_legs: int
    fixture_legs: int
    observed_provider_legs: None = None


def preview(spec: Preview) -> Plan:
    # Only the offline fixture emits these illustrative epochs. They are never used as
    # trading instants, or substituted for real discovery responses.
    from data.synthetic_chain import SyntheticChain

    choices = [dict(date=t.strftime("%d-%m-%Y"), expiry=str(int(t.timestamp()))) for t in EXPIRIES.values()]
    day = EXPIRIES[spec.cycle].strftime("%d-%m-%Y")
    nearest = discovery(spec.strikes)
    selected = select_expiry(nearest, choices, day)
    sample = SyntheticChain().snapshot(spec.cycle, "fresh")
    return Plan(nearest=nearest, selected=selected, expiry_date=day,
                requested_legs=2 * (2 * spec.strikes + 1), fixture_legs=len(sample.contracts))
