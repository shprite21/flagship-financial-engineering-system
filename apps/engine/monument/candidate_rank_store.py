"""Private registry binding for offline Monument rank research."""

from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Record
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest, now
from monument import candidate_rank as rank, decisions, snapshots

_UNAVAILABLE = "Artifact unavailable or wrong type"
_CONTEXT = "monument_candidate_rank_context_v1"


class Request(Record):
    tape: Digest
    minute: int = Field(ge=1, le=44)


class Reveal(Record):
    tape: Digest


class Restore(Request):
    kind: Literal["issue", "review"]
    id: Digest
    file_sha256: Digest


def _pack(evidence):
    body = evidence.model_dump(mode="json")
    return snapshots.Package(id=digest(dict(kind=snapshots.KIND,body=body)),body=evidence)


def _inputs(store, tape_id):
    tape = decisions.path(store,tape_id)
    primary = tape.anchor.body.inputs
    cycle = "monthly" if primary.cycle=="weekly" else "weekly"
    fixture = SyntheticChain()
    return tape,_pack(snapshots.compute(fixture.snapshot(cycle,primary.scenario)))


def _encode(package):
    return canonical(package.model_dump(mode="json")).encode()


def _lane(tape):
    # In the current synthetic generator, option values on the selected tape
    # are not used by the ranker. Only spot path and per-side receipt times are.
    model = tape.model
    return (rank.context(tape.anchor), model.start, model.seed, model.spot, model.spot_vol,
            model.latency, model.selected if model.latency=="delayed" else None)


def _same_lane(store, recorded_id, requested_id, requested_tape=None):
    if recorded_id == requested_id:
        return True
    if requested_tape is None:
        requested_tape = decisions.path(store,requested_id)
    return _lane(decisions.path(store,recorded_id)) == _lane(requested_tape)


def _bind(store, issue, tape_id, tape):
    body = canonical(issue.book.model_dump(mode="json"))
    if issue.id != decisions.key(rank.ISSUE_KIND,issue.book) or issue.review is not None:
        raise ValueError("Invalid rank issue")
    with store.db() as db:
        db.execute(f"""CREATE TABLE IF NOT EXISTS {_CONTEXT} (
            issue_id TEXT PRIMARY KEY NOT NULL,
            tape_id TEXT NOT NULL CHECK(length(tape_id)=64)
        )""")
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS {_CONTEXT}_no_update
            BEFORE UPDATE ON {_CONTEXT}
            BEGIN SELECT RAISE(ABORT, 'immutable'); END""")
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS {_CONTEXT}_no_delete
            BEFORE DELETE ON {_CONTEXT}
            BEGIN SELECT RAISE(ABORT, 'immutable'); END""")
        db.execute(f"INSERT OR IGNORE INTO {_CONTEXT}(issue_id,tape_id) VALUES(?,?)",(issue.id,tape_id))
        bound = db.execute(f"SELECT tape_id FROM {_CONTEXT} WHERE issue_id=?",(issue.id,)).fetchone()[0]
        # Use the registry's normal content-addressed format, in the same transaction as the provenance.
        db.execute("INSERT OR IGNORE INTO artifacts(id,kind,body,created) VALUES(?,?,?,?)",
                   (issue.id,rank.ISSUE_KIND,body,now()))
        if db.execute("SELECT kind,body FROM artifacts WHERE id=?",(issue.id,)).fetchone() != (rank.ISSUE_KIND,body):
            raise ValueError("Stored rank issue identity differs")
    if not _same_lane(store,bound,tape_id,tape):
        raise ValueError("Rank issue is already bound to another synthetic scenario")


def _publish_companion(store, companion):
    try:
        original = snapshots.package(store,companion.id)
    except ValueError as exc:
        if str(exc) != _UNAVAILABLE:
            raise
        inputs = companion.body.inputs
        published = snapshots.publish(store,SyntheticChain(),inputs.cycle,inputs.scenario)
        if published.id != companion.id:
            raise ValueError("Restored companion snapshot differs")
    else:
        if original != companion:
            raise ValueError("Stored companion snapshot differs")


def create(store: Store, requested: Request) -> rank.Package:
    tape, companion = _inputs(store,requested.tape)
    issue = rank.freeze(tape,companion,requested.minute)
    _publish_companion(store,companion)
    _bind(store,issue,requested.tape,tape)
    return issue


def _context(store, issue_id):
    with store.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(_CONTEXT,)).fetchone():
            raise ValueError("Frozen rank tape is unavailable")
        result = db.execute(f"SELECT tape_id FROM {_CONTEXT} WHERE issue_id=?",(issue_id,)).fetchone()
    if result is None:
        raise ValueError("Frozen rank tape is unavailable")
    return result[0]


def _issue(store, key, required_tape=None, raw=None):
    if raw is None:
        raw = store.get(key,rank.ISSUE_KIND)
    saved = rank.Book.model_validate_json(canonical(raw))
    tape_id = _context(store,key)
    if required_tape is not None and not _same_lane(store,tape_id,required_tape):
        raise ValueError("The supplied tape does not match the frozen rank context")
    # Always score the tape bound by the first successful freeze. An alias
    # merely reopens the same immutable research study in another chart.
    tape, companion = _inputs(store,tape_id)
    rebuilt = rank.freeze(tape,companion,saved.minute)
    if rebuilt.id != key or rebuilt.book != saved:
        raise ValueError("Stored rank issue does not replay")
    return rebuilt,tape,companion


def review(store: Store, key: str, request: Reveal) -> rank.Package:
    issue,tape,companion = _issue(store,key,request.tape)
    result = rank.reveal(issue,tape,companion)
    if store.put(rank.REVIEW_KIND,result.review.model_dump(mode="json")) != result.id:
        raise ValueError("Review registry identity differs")
    return result


def read(store: Store, key: str) -> rank.Package:
    try:
        raw = store.get(key,rank.ISSUE_KIND)
    except ValueError as exc:
        if str(exc) != _UNAVAILABLE:
            raise
        saved = rank.Review.model_validate_json(canonical(store.get(key,rank.REVIEW_KIND)))
        issue,tape,companion = _issue(store,saved.issue_id)
        rebuilt = rank.reveal(issue,tape,companion)
        if rebuilt.id != key or rebuilt.review != saved:
            raise ValueError("Stored rank review does not replay")
        return rebuilt
    return _issue(store,key,raw=raw)[0]


def export(store: Store, key: str) -> bytes:
    return _encode(read(store,key))


def restore(store: Store, requested: Restore) -> rank.Package:
    """Rebuild a known export from stored local inputs; accept no supplied observations."""
    tape,companion = _inputs(store,requested.tape)
    issue = rank.freeze(tape,companion,requested.minute)
    result = issue if requested.kind=="issue" else rank.reveal(issue,tape,companion)
    if result.id != requested.id or digest(_encode(result)) != requested.file_sha256:
        raise ValueError("Export does not match the recorded synthetic tape and engine")
    _publish_companion(store,companion)
    _bind(store,issue,requested.tape,tape)
    if result.review is not None and store.put(rank.REVIEW_KIND,result.review.model_dump(mode="json")) != result.id:
        raise ValueError("Restored rank review identity differs")
    return result
