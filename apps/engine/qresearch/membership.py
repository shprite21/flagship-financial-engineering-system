"""Bitemporal membership of a supplied security universe."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class MembershipEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: str = Field(min_length=1, max_length=100)
    instrument_id: str = Field(min_length=1, max_length=120)
    symbol: str = Field(min_length=1, max_length=30)
    effective_at: AwareDatetime
    available_at: AwareDatetime
    state: Literal["member", "removed", "suspended", "delisted"]
    source: str = Field(min_length=5, max_length=512)
    exit_proceeds_per_share: float | None = Field(None, ge=0, allow_inf_nan=False)

    @field_validator("available_at", "effective_at")
    @classmethod
    def utc(cls, value):
        return value.astimezone(timezone.utc)


class MembershipBook:
    """Select visible revisions before testing their effective times."""

    def __init__(self, events, instrument_ids):
        self.ids = tuple(instrument_ids)
        if len(set(self.ids)) != len(self.ids):
            raise ValueError("Duplicate persistent security identity")
        self.events = sorted((MembershipEvent.model_validate(e) for e in events),
                             key=lambda e: (e.available_at, e.event_id))
        identities = {}
        revisions = set()
        for e in self.events:
            if e.instrument_id not in self.ids:
                raise ValueError("Membership instrument is missing from the declared coverage")
            if identities.setdefault(e.event_id, e.instrument_id) != e.instrument_id:
                raise ValueError("A revision must identify the original instrument")
            revision = (e.event_id, e.available_at)
            if revision in revisions:
                raise ValueError("Duplicate membership event and availability timestamp")
            revisions.add(revision)
            if e.exit_proceeds_per_share is not None and e.state != "delisted":
                raise ValueError("Only a delisting can declare exit proceeds")

    def snapshot(self, effective: datetime, known: datetime):
        if effective.utcoffset() is None or known.utcoffset() is None:
            raise ValueError("Both membership clocks require a UTC offset")
        visible = {}
        for event in self.events:
            if event.available_at > known:
                break
            visible[event.event_id] = event
        by_id = {}
        seen = set()
        for event in visible.values():
            if event.effective_at > effective:
                continue
            key = (event.instrument_id, event.effective_at)
            if key in seen:
                raise ValueError("Conflicting visible events have the same instrument and effective instant")
            seen.add(key)
            previous = by_id.get(event.instrument_id)
            if previous is None or previous.effective_at < event.effective_at:
                by_id[event.instrument_id] = event
        return {key: by_id.get(key) for key in self.ids}

    def ledger(self, effective, known):
        rows = []
        for instrument_id, event in self.snapshot(effective, known).items():
            row = dict(instrument_id=instrument_id, decision_at=known.isoformat(),
                       evaluated_for=effective.isoformat(), eligible=False, state="unknown")
            if event:
                row.update(event.model_dump(mode="json"), eligible=event.state == "member",
                           unvalued_exit=event.state == "delisted" and event.exit_proceeds_per_share is None)
            rows.append(row)
        return rows


class MembershipAuditConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    universe_name: str = Field("", max_length=160)
    source_coverage: str = Field("", max_length=512)
    mode: Literal["historical", "synthetic"] = "historical"
    instrument_ids: list[str] = Field(default_factory=list, max_length=3000)
    events: list[MembershipEvent] = Field(default_factory=list, max_length=15000)
    formation_times: list[AwareDatetime] = Field(default_factory=list, max_length=5000)


def membership_audit(config, cancel=lambda:False, progress=lambda *_:None):
    if not (config.universe_name.strip() and config.source_coverage.strip() and config.instrument_ids
            and config.events and config.formation_times):
        raise ValueError("Supply the universe, source coverage, instrument IDs, dated events and formation times")
    times = config.formation_times
    if len(times)*len(config.instrument_ids)>50000 or len(times)*len(config.events)>1_000_000:
        raise ValueError("Reduce the membership query size")
    if any(a>=b for a,b in zip(times,times[1:])):
        raise ValueError("Formation times must increase")
    book = MembershipBook(config.events, config.instrument_ids)
    ledger, formation = [], []
    for i,when in enumerate(times):
        if cancel():
            raise InterruptedError()
        when = when.astimezone(timezone.utc)
        rows = book.ledger(when,when)
        formation.append(dict(formation=when.isoformat(),eligible=sum(r["eligible"] for r in rows),
                              unknown=sum(r["state"]=="unknown" for r in rows),
                              unvalued_exits=sum(r.get("unvalued_exit",False) for r in rows)))
        ledger.extend(rows)
        progress(i+1,len(times))
    synthetic = config.mode=="synthetic"
    classification = "Partially verified"
    if synthetic:
        classification = "Synthetic"
    elif any(r["unknown"] for r in formation):
        classification = "Insufficient historical coverage"
    return dict(name=config.universe_name+" · dated membership", synthetic=synthetic,
                results={"Formation coverage":{"metrics":{"classification":classification},"formations":formation},
                         "Security history":{"observations":ledger}},
                limitations=[config.source_coverage,
                             "An issuer can change ticker while retaining its security ID. Missing delisting proceeds leave the exit unvalued. Source completeness requires independent records."])
