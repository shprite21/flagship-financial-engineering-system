"""Immutable Parquet quote partitions and a bounded, source-matched history reader."""
import json
import os
import re
from contextlib import contextmanager
from uuid import uuid4

import duckdb

from data.index_chain import Capture, Digest, Instant, Record
from evidence.storage import Store, canonical, digest

BRONZE = "index_observations_v1"
MANIFEST = "index_partition_v1"


class Point(Record):
    snapshot: Digest
    cutoff: Instant
    event: Instant | None
    received: Instant | None
    bid: float | None
    ask: float | None
    last: float | None
    volume: int | None
    oi: int | None
    reasons: tuple[str, ...]


@contextmanager
def connection():
    # The only file arguments used below are internally constructed partition paths.
    try:
        with duckdb.connect(config={"threads": "1", "memory_limit": "128MB",
                                   "autoinstall_known_extensions": "false",
                                   "autoload_known_extensions": "false"}) as con:
            yield con
    except duckdb.Error:
        raise ValueError("Local Parquet operation failed") from None


def folder(store):
    return store.root / "chains" / "IN" / "options"


def path_for(store, session, key):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", session) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Invalid partition identity")
    return folder(store) / session / "synthetic-v1" / (key + ".parquet")


def verify_file(store, manifest):
    path = path_for(store, manifest["session"], manifest["snapshot"])
    if (not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(store.root.resolve())
            or path.stat().st_size != manifest["size"] or digest(path.read_bytes()) != manifest["sha256"]):
        raise ValueError("Partition unavailable or changed")
    return path


def index(store):
    with store.db() as db:
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS index_chain_snapshot
            ON artifacts(json_extract(body,'$.snapshot')) WHERE kind='index_partition_v1'""")
        db.execute("""CREATE INDEX IF NOT EXISTS index_chain_cutoff
            ON artifacts(json_extract(body,'$.source'),json_extract(body,'$.expiry'),
                         json_extract(body,'$.as_of')) WHERE kind='index_partition_v1'""")


def manifest_for(store, key):
    with store.db() as db:
        row = db.execute("""SELECT id FROM artifacts WHERE kind='index_partition_v1'
            AND json_extract(body,'$.snapshot')=?""", (key,)).fetchone()
    return store.get(row[0], MANIFEST) if row else None


def publish_partition(store: Store, capture: Capture, result, key: str):
    """Publish the manifest only after round-tripping and flushing the entire file."""
    if capture.rights != "synthetic-local-export" or capture.provider != "synthetic-v1":
        raise ValueError("Unapproved retention scope")
    index(store)
    prior = manifest_for(store, key)
    if prior:
        verify_file(store, prior)
        if digest(store.get(prior["bronze"], BRONZE)) != result.input_sha256:
            raise ValueError("Source observations differ")
        return prior
    raw = capture.model_dump(mode="json")
    bronze = store.put(BRONZE, raw)
    final = path_for(store, capture.session, key)
    final.parent.mkdir(parents=True, exist_ok=True)
    if not final.parent.resolve().is_relative_to(store.root.resolve()):
        raise ValueError("Invalid partition location")
    temp = final.with_name(uuid4().hex + ".tmp")
    rows = []
    for leg in result.legs:
        item = leg.instrument
        quote = leg.quote.model_dump(mode="json") if leg.quote else {}
        rows.append((key, result.input_sha256, item.contract, item.version(), item.strike,
                     item.side, raw["cutoff"], quote.get("event"), quote.get("received"),
                     quote.get("sequence"), quote.get("bid"), quote.get("ask"),
                     quote.get("bid_size"), quote.get("ask_size"), quote.get("last"),
                     quote.get("volume"), quote.get("oi"), canonical(leg.reasons)))
    try:
        with connection() as db:
            db.execute("""CREATE TABLE chain(snapshot VARCHAR, input_hash VARCHAR, contract VARCHAR,
                instrument VARCHAR, strike DOUBLE, side VARCHAR, cutoff VARCHAR, event_at VARCHAR,
                received VARCHAR, source_seq BIGINT, bid DOUBLE, ask DOUBLE, bid_size BIGINT,
                ask_size BIGINT, last_price DOUBLE, volume BIGINT, oi BIGINT, reasons VARCHAR)""")
            db.executemany("INSERT INTO chain VALUES (" + ",".join(["?"] * 18) + ")", rows)
            db.execute("COPY chain TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(temp)])
            if db.execute("SELECT * FROM read_parquet(?, hive_partitioning=false) ORDER BY strike,side",
                          [str(temp)]).fetchall() != rows:
                raise ValueError("Partition round trip failed")
        with temp.open("rb+") as stream:
            os.fsync(stream.fileno())
        checksum = digest(temp.read_bytes())
        manifest = dict(schema_version=1, bronze=bronze, snapshot=key, source=result.source_sha256,
                        as_of=capture.cutoff.isoformat(timespec="microseconds"),
                        provider=capture.provider, rights=capture.rights, cutoff=raw["cutoff"],
                        expiry=raw["expiry"], session=capture.session, watermark=result.watermark,
                        sha256=checksum, size=temp.stat().st_size, rows=len(rows), duckdb=duckdb.__version__)
        try:
            # Windows rename fails if the destination exists. POSIX rename would overwrite.
            if os.name == "nt":
                os.rename(temp, final)
            else:
                os.link(temp, final)
        except FileExistsError:
            verify_file(store, manifest)
        store.put(MANIFEST, manifest)
        if manifest_for(store, key) != manifest:
            raise ValueError("Divergent partition manifest")
        return manifest
    finally:
        temp.unlink(missing_ok=True)


def contract_history(store, kind, key, result, contract, limit=60):
    """Read committed versions only. Never join across calculation versions or revised terms."""
    item = next((leg.instrument for leg in result.legs if leg.instrument.contract == contract), None)
    if item is None or not 1 <= limit <= 120:
        raise ValueError("Contract outside snapshot or invalid limit")
    view = result.model_dump(mode="json")
    with store.db() as db:
        ids = db.execute("""SELECT m.id FROM artifacts m JOIN artifacts g
            ON json_extract(m.body,'$.snapshot')=g.id AND g.kind=?
            WHERE m.kind='index_partition_v1' AND json_extract(m.body,'$.source')=?
            AND json_extract(m.body,'$.expiry')=? AND json_extract(m.body,'$.as_of')<=?
            AND json_extract(m.body,'$.provider')=? AND json_extract(m.body,'$.rights')=?
            ORDER BY json_extract(m.body,'$.as_of') DESC, m.id LIMIT ?""",
                         (kind, result.source_sha256, view["expiry"], result.cutoff.isoformat(timespec="microseconds"),
                          result.provider, result.rights, limit)).fetchall()
    manifests = [store.get(row[0], MANIFEST) for row in ids]
    if key not in {m["snapshot"] for m in manifests}:
        raise ValueError("No matching history partition")
    paths = [str(verify_file(store, m)) for m in manifests]
    with connection() as db:
        rows = db.execute("""SELECT snapshot,cutoff,event_at,received,bid,ask,last_price,volume,oi,reasons
            FROM read_parquet(?, hive_partitioning=false) WHERE contract=? AND instrument=?
            ORDER BY CAST(cutoff AS TIMESTAMPTZ) DESC, snapshot""", [paths, contract, item.version()]).fetchall()
    if key not in {row[0] for row in rows}:
        raise ValueError("Contract history incomplete")
    names = ("snapshot", "cutoff", "event", "received", "bid", "ask", "last", "volume", "oi")
    return [Point.model_validate_json(canonical({**dict(zip(names, row)), "reasons": json.loads(row[-1])}))
            for row in rows]


def audit(store, kind):
    """Report incomplete publications and orphan files without modifying any evidence."""
    listed = set()
    incomplete = []
    with store.db() as db:
        refs = db.execute("""SELECT m.id,g.id FROM artifacts m LEFT JOIN artifacts g
            ON g.id=json_extract(m.body,'$.snapshot') AND g.kind=? WHERE m.kind=?""", (kind, MANIFEST)).fetchall()
    for ref, key in refs:
        manifest = store.get(ref, MANIFEST)
        store.get(manifest["bronze"], BRONZE)
        listed.add(verify_file(store, manifest))
        if key:
            store.get(key, kind)
        else:
            incomplete.append(manifest["snapshot"])
    found = {p for p in folder(store).rglob("*") if p.is_file()}
    return dict(manifests=len(refs), incomplete=sorted(incomplete),
                orphans=sorted(str(p.relative_to(folder(store))) for p in found - listed))
