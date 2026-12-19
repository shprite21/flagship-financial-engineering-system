"""Offline snapshot acquisition is explicit. No raw input, provider login or order route."""
from datetime import datetime
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from pydantic import Field, ValidationError

from data.chain_partitions import Point, contract_history
from data.fyers_chain import Plan, Preview, preview
from data.fyers_policy import RESTRICTION
from data.index_chain import Cycle, Digest, Identifier, Instant, Record, Scenario
from data.nse_fo import Coverage
from data.nse_identities import Timeline
from data.synthetic_chain import EXPIRIES, SyntheticChain
from evidence.storage import Store, canonical
from monument import attribution, candidate_rank, candidate_rank_store, capture_log, channel, correlation, coverage, decisions, forecasts, participation, receipts, surface, tape, variance
from monument import paper_rehearsal_journal, rehearsal_view
from monument.intraday import Request as TapeRequest
from monument.schedule import Status, inspect
from monument.restore import Restore, restore
from monument.supervision import Monitor, monitor
from monument.snapshots import KIND, Snapshot, package, publish, read


class Selection(Record):
    provider: Literal["synthetic-v1", "fyers"]
    cycle: Cycle
    scenario: Scenario


class Profile(Record):
    provider: Literal["synthetic-v1"]
    expiries: dict[Cycle, Instant]
    fyers: Literal["restricted"]
    execution: Literal["disabled"]


def routes(get_store):
    router = APIRouter(prefix="/api/research/monument", tags=["Monument"])
    channel.attach(router, get_store)
    registry = Annotated[Store, Depends(get_store)]

    @router.get("/profile", response_model=Profile)
    def profile():
        return Profile(provider="synthetic-v1", expiries=EXPIRIES,
                       fyers="restricted", execution="disabled")

    @router.post("/discovery", response_model=Plan)
    def preview_discovery(selection: Preview):
        return preview(selection)

    @router.post("/restore", response_model=Snapshot)
    def restore_snapshot(selection: Restore, db: registry):
        try:
            return restore(db, selection)
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Local storage unavailable. Retry.") from None
        except ValueError:
            raise HTTPException(409, "Use an unchanged synthetic export from this engine version.") from None

    def verified_release(reader, *args):
        try:
            return reader(*args)
        except OSError:
            raise HTTPException(503, "Historical coverage unavailable.") from None
        except ValueError:
            raise HTTPException(409, "Historical coverage verification failed.") from None

    @router.get("/coverage", response_model=Coverage)
    def archive_coverage():
        return verified_release(coverage.load)

    @router.get("/coverage/receipts", response_model=Timeline)
    def receipt_timeline():
        return verified_release(receipts.load)

    @router.get("/coverage/as-of/{cutoff}", response_model=receipts.Export)
    def dated_coverage(cutoff: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z$")]):
        try:
            when = datetime.fromisoformat(cutoff)
        except ValueError:
            raise HTTPException(422, "Invalid UTC cutoff.") from None
        result = verified_release(receipts.as_of, when)
        return Response(canonical(result.model_dump(mode="json")), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-reports-{result.id}.json"'})

    @router.get("/monitor", response_model=Monitor)
    def worker_status(db: registry):
        try:
            return monitor(db)
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Worker status unavailable.") from None
        except ValueError:
            raise HTTPException(409, "Worker journal verification failed.") from None

    @router.get("/monitor/export/{head}", response_model=capture_log.Archive,
                responses={404: {"description": "Channel unavailable"}, 409: {"description": "Check journal or head"},
                           413: {"description": "Archive limit"}, 503: {"description": "Storage unavailable"}})
    def export_capture_log(head: Digest, db: registry):
        try:
            raw = capture_log.export(db, head)
        except LookupError:
            raise HTTPException(404, "No capture channel in this profile.") from None
        except capture_log.LimitExceeded:
            raise HTTPException(413, "Capture log exceeds the export limit.") from None
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Capture storage unavailable.") from None
        except ValueError:
            raise HTTPException(409, "Revalidate capture history, source and head.") from None
        return Response(raw, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-capture-{head}.json"'})

    @router.get("/schedule", response_model=Status)
    def schedule(db: registry):
        try:
            return inspect(db)
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Schedule storage unavailable.") from None
        except ValueError:
            raise HTTPException(409, "Schedule verification failed.") from None

    @router.post("/snapshots", response_model=Snapshot)
    def snapshot(selection: Selection, db: registry):
        if selection.provider != "synthetic-v1":
            raise HTTPException(409, RESTRICTION)
        try:
            return publish(db, SyntheticChain(), selection.cycle, selection.scenario)
        except (sqlite3.Error, OSError, ValueError):
            raise HTTPException(503, "Capture failed. Check local storage and engine version.") from None

    def retrieve(db, key, reader):
        try:
            return reader(db, key)
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Local storage unavailable. Retry.") from None
        except ValidationError:
            raise HTTPException(409, "Snapshot schema mismatch.") from None
        except ValueError as exc:
            if str(exc) == "Artifact unavailable or wrong type":
                raise HTTPException(404, "Snapshot unavailable in this profile.") from None
            raise HTTPException(409, "Snapshot integrity check failed.") from None

    @router.post("/rehearsal/verify", response_model=rehearsal_view.View)
    async def view_rehearsal(request: Request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415, "Choose a synthetic journal JSON export.")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > paper_rehearsal_journal.MAX_BUNDLE_BYTES:
                raise HTTPException(413, "Rehearsal export exceeds 512,000 bytes.")
            raw.extend(chunk)
        try:
            return await run_in_threadpool(rehearsal_view.verify_view, bytes(raw))
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
            raise HTTPException(409, "The synthetic journal could not be replayed and reconciled.") from None

    @router.post("/decisions", response_model=decisions.Package)
    def issue_decision(selection: decisions.Request, db: registry):
        return retrieve(db, selection, decisions.create)

    @router.post("/decisions/{key}/reviews", response_model=decisions.Package)
    def review_decision(key: Digest, selection: decisions.Reveal, db: registry):
        return retrieve(db, key, lambda registry, value: decisions.review(registry, value, selection))

    @router.get("/decisions/{key}", response_model=decisions.Package)
    def read_decision(key: Digest, db: registry):
        return retrieve(db, key, decisions.read)

    @router.get("/decisions/{key}/export", response_class=Response)
    def export_decision(key: Digest, db: registry):
        value = retrieve(db, key, decisions.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-decision-{key}.json"'})

    @router.post("/candidate-rank", response_model=candidate_rank.Package)
    def issue_candidate_rank(selection: candidate_rank_store.Request, db: registry):
        return retrieve(db, selection, candidate_rank_store.create)

    @router.post("/candidate-rank/restore", response_model=candidate_rank.Package)
    def restore_candidate_rank(selection: candidate_rank_store.Restore, db: registry):
        return retrieve(db, selection, candidate_rank_store.restore)

    @router.post("/candidate-rank/{key}/review", response_model=candidate_rank.Package)
    def review_candidate_rank(key: Digest, selection: candidate_rank_store.Reveal, db: registry):
        return retrieve(db, key, lambda registry, value: candidate_rank_store.review(registry, value, selection))

    @router.get("/candidate-rank/{key}", response_model=candidate_rank.Package)
    def read_candidate_rank(key: Digest, db: registry):
        return retrieve(db, key, candidate_rank_store.read)

    @router.get("/candidate-rank/{key}/export", response_class=Response)
    def export_candidate_rank(key: Digest, db: registry):
        value = retrieve(db, key, candidate_rank_store.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-candidate-rank-{key}.json"'})

    @router.post("/variance", response_model=variance.View)
    def study_variance(selection: variance.Request, db: registry):
        return retrieve(db, selection, variance.create)

    @router.get("/variance/{key}", response_model=variance.View)
    def read_variance(key: Digest, db: registry):
        return retrieve(db, key, variance.read)

    @router.get("/variance/{key}/export", response_class=Response)
    def export_variance(key: Digest, db: registry):
        value = retrieve(db, key, variance.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-variance-{key}.json"'})

    @router.post("/correlation", response_model=correlation.View)
    def study_correlation(selection: correlation.Request, db: registry):
        return retrieve(db, selection, correlation.create)

    @router.get("/correlation/{key}", response_model=correlation.View)
    def read_correlation(key: Digest, db: registry):
        return retrieve(db, key, correlation.read)

    @router.get("/correlation/{key}/export", response_class=Response)
    def export_correlation(key: Digest, db: registry):
        value = retrieve(db, key, correlation.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-correlation-{key}.json"'})

    @router.post("/breadth", response_model=participation.View)
    def study_breadth(selection: participation.Request, db: registry):
        return retrieve(db, selection, participation.create)

    @router.get("/breadth/{key}", response_model=participation.View)
    def read_breadth(key: Digest, db: registry):
        return retrieve(db, key, participation.read)

    @router.get("/breadth/{key}/export", response_class=Response)
    def export_breadth(key: Digest, db: registry):
        value = retrieve(db, key, participation.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-breadth-{key}.json"'})

    @router.post("/attributions", response_model=attribution.Export)
    def score_terms(selection: attribution.Request, db: registry):
        return retrieve(db, selection, attribution.create)

    @router.get("/attributions/{key}/export", response_class=Response)
    def export_terms(key: Digest, db: registry):
        value = retrieve(db, key, attribution.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-attribution-{key}.json"'})

    @router.post("/forecasts", response_model=forecasts.View)
    def issue_forecasts(selection: forecasts.Request, db: registry):
        return retrieve(db, selection, forecasts.create)

    @router.post("/forecasts/{key}/reviews", response_model=forecasts.View)
    def review_forecasts(key: Digest, selection: forecasts.Reveal, db: registry):
        return retrieve(db, key, lambda store, ref: forecasts.review(store, ref, selection))

    @router.get("/forecasts/{key}", response_model=forecasts.View)
    def read_forecasts(key: Digest, db: registry):
        return retrieve(db, key, forecasts.read)

    @router.get("/forecasts/{key}/export", response_class=Response)
    def export_forecasts(key: Digest, db: registry):
        value = retrieve(db, key, forecasts.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-forecast-{key}.json"'})

    @router.post("/surfaces", response_model=surface.View)
    def new_surface(selection: surface.Request, db: registry):
        return retrieve(db, selection, surface.create)

    @router.get("/surfaces/{key}/export", response_class=Response)
    def surface_export(key: Digest, db: registry):
        value = retrieve(db, key, surface.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-surface-{key}.json"'})

    @router.post("/tapes", response_model=tape.Frame)
    def new_tape(selection: TapeRequest, db: registry):
        return retrieve(db, selection, tape.create)

    @router.get("/tapes/{key}/frames/{minute}", response_model=tape.Frame)
    def tape_frame(key: Digest, minute: Annotated[int, Field(ge=1, le=60)], db: registry):
        return retrieve(db, key, lambda store, ref: tape.project(store, ref, minute))

    @router.get("/tapes/{key}/export", response_class=Response)
    def tape_export(key: Digest, db: registry):
        value = retrieve(db, key, tape.export)
        return Response(value, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-tape-{key}.json"'})

    @router.get("/snapshots/{key}", response_model=Snapshot)
    def recall(key: Digest, db: registry):
        return retrieve(db, key, read)

    @router.get("/snapshots/{key}/history/{contract}", response_model=list[Point])
    def history(key: Digest, contract: Identifier, db: registry):
        snapshot = retrieve(db, key, read)
        if not any(leg.instrument.contract == contract for leg in snapshot.chain.legs):
            raise HTTPException(404, "Contract unavailable in this snapshot.")
        return retrieve(db, key, lambda registry, k: contract_history(
            registry, KIND, k, snapshot.chain, contract))

    @router.get("/snapshots/{key}/export", response_class=Response,
                responses={200: {"content": {"application/json": {}}}})
    def export(key: Digest, db: registry):
        saved = retrieve(db, key, package)
        return Response(canonical(saved.model_dump(mode="json")), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="monument-{key}.json"'})

    return router
