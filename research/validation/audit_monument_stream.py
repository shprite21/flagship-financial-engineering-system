"""Independent stdlib audit for the interrupted synthetic run in verify-monument.mjs."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def key(data):
    return sha256(encode(data)).hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def instant(stamp):
    t = datetime.fromisoformat(stamp)
    check(t.utcoffset() == timedelta(0), "Non-UTC event")
    return t


def history(db, kind, identity, seq_field="sequence"):
    records, prev, clock = [], identity, None
    for raw, timestamp in db.execute("SELECT body,created FROM events WHERE action=? AND artifact=? ORDER BY seq",
                                     (kind, identity)):
        row = json.loads(raw)
        at = instant(row["at"])
        check(row[seq_field] == len(records) + 1 and row["previous"] == prev, "Broken journal link")
        check(at == instant(timestamp) and (clock is None or at >= clock), "Invalid journal clock")
        prev, clock = key(row), at
        records.append(row)
    return records, prev


def check_receipt(data, objects, receipt):
    snapshot = receipt["snapshot"]
    saved = objects["monument_chain_v1"][snapshot]
    result = saved["result"]
    partition, = [v for v in objects["index_partition_v1"].values() if v["snapshot"] == snapshot]
    raw = objects["index_observations_v1"][partition["bronze"]]
    check(raw == saved["inputs"] and key(raw) == result["input_sha256"], "Input mismatch")
    check(raw["provider"] == partition["provider"] == result["provider"] == "synthetic-v1"
          and raw["session"] == partition["session"] == "2026-12-14"
          and raw["rights"] == partition["rights"] == "synthetic-local-export"
          and result["execution"] == "disabled", "Unexpected source or permission")
    check(all(receipt[k] == result[k] for k in ("cutoff", "cycle", "scenario", "expected", "received",
                                                 "usable", "watermark")), "Receipt statistics mismatch")
    check(result["expected"] == len(result["legs"]) == partition["rows"] == 42
          and result["cutoff"] == raw["cutoff"] == partition["cutoff"]
          and result["expiry"] == raw["expiry"] == partition["expiry"]
          and result["watermark"] == partition["watermark"]
          and result["source_sha256"] == partition["source"], "Inconsistent chain")
    path = data / "chains/IN/options/2026-12-14/synthetic-v1" / (snapshot + ".parquet")
    check(path.resolve().is_relative_to(data) and path.stat().st_size == partition["size"]
          and sha256(path.read_bytes()).hexdigest() == partition["sha256"] == receipt["partition"],
          "Changed quote partition")


def audit(folder):
    data = (folder / "FLAGSHIP/evidence").resolve(strict=True)
    browser = json.loads((folder / "checks.json").read_bytes())
    check(not (folder / "failure.png").exists() and not browser["errors"]
          and browser["failures"] == [["/integrations/engine/api/research/monument/snapshots", 503]],
          "Unexpected browser failure")
    raw = (folder / "capture-log.json").read_bytes()
    archive = json.loads(raw)
    report = browser["results"][-1]
    body = archive["body"]
    check(raw == encode(archive) and archive["id"] == key(body) == report["proof"]["id"],
          "Different capture log")
    check(body["scope"] == "research.monument.capture" and body["schema_version"] == 1,
          "Wrong archive scope")
    journal, cursor = body["schedule"], body["cursor"]
    check(journal == report["schedule"] and journal["execution"] == "disabled" and journal["state"] == "complete",
          "Browser and exported schedule differ")
    stream, channel = journal["stream"], cursor["channel"]
    objects = {}
    uri = (data / "registry.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        for digest, kind, content in db.execute("SELECT id,kind,body FROM artifacts"):
            item = json.loads(content)
            check(key({"kind": kind, "body": item}) == digest, "Changed registry artifact")
            objects.setdefault(kind, {})[digest] = item
        check(objects["monument_schedule_v1"][stream] == journal["plan"] and
              objects["monument_capture_channel_v1"][channel]["scope"] == body["scope"], "Profile mismatch")
        steps, head = history(db, "monument_step_v1", stream, "seq")
        sessions, session_head = history(db, "monument_channel_session_v1", channel)
        run, count, supervisor_head = db.execute("SELECT run,seq,head FROM monument_watch WHERE id=1").fetchone()
        monitor, last = history(db, "monument_monitor_v1", run)
        check(len(monitor) == count == 6 and last == supervisor_head and monitor[-1] == report["supervisor"]["latest"]
              and objects["monument_supervision_v1"][run]["stream"] == stream and monitor[-1]["head"] == head
              and monitor[-1]["phase"] == "complete" and monitor[-1]["attempt"] == 2
              and monitor[2]["reason"] == "exit" and monitor[2]["phase"] == "waiting",
              "Missing interruption and recovery")
        check(db.execute("SELECT stream,head,owner FROM monument_lease WHERE id=1").fetchone()
              == (stream, head, None), "Missing committed schedule")
        check(db.execute("SELECT channel,head FROM monument_channel_head").fetchall()
              == [(channel, session_head)], "Missing committed session")
    check([s["action"] for s in steps] == ["start", "saved", "saved", "pause", "resume", "saved", "saved",
                                          "takeover", *(["saved"] * 6), "complete"], "Unexpected replay order")
    check(body["changes"] == [{"step": s, "event_id": key(s)} for s in steps]
          and head == cursor["head"] == journal["head"] == report["proof"]["head"]
          and cursor["sequence"] == journal["sequence"] == len(steps), "Schedule head mismatch")
    receipts = []
    for step in steps:
        check(step["cursor"] == len(receipts) and step["stream"] == stream, "Wrong receipt position")
        if step["action"] == "saved":
            check(step["receipt"]["recorded"] == step["at"], "Receipt timestamp mismatch")
            check_receipt(data, objects, step["receipt"])
            receipts.append(step["receipt"])
    slots = [(case, cycle) for case in ("fresh", "stale", "partial", "crossed", "recovered")
             for cycle in ("weekly", "monthly")]
    check(receipts == journal["receipts"] and len({r["snapshot"] for r in receipts}) == 10
          and [(r["scenario"], r["cycle"]) for r in receipts] == slots,
          "Duplicate or missing snapshot")
    check(len(sessions) == 6 and all(s["channel"] == channel for s in sessions)
          and body["sessions"] == sessions[:-1] and body["session_head"] == key(sessions[-2])
          and instant(sessions[-2]["at"]) <= instant(body["observed_at"]) <= instant(sessions[-1]["at"]),
          "Exported session prefix mismatch")
    check([s["event"] for s in sessions] == ["connected", "disconnect"] * 3
          and [s["cursor"] for s in sessions] == [0, 0, 4, 4, 7, 15], "Wrong reconnect sequence")
    check(len({s["session"] for s in sessions}) == 3, "Reused session")
    gap = report["stream"]
    check(gap["resume"] == {**cursor, "head": key(steps[3]), "sequence": 4}
          and gap["after"] == 7 and gap["recoveredEvents"] == 3 and gap["final"] == 15,
          "Reconnect report mismatch")
    frames = 0
    for socket, opened, closed in zip(browser["streams"], sessions[::2], sessions[1::2], strict=True):
        check(opened["session"] == closed["session"] and not socket["socketErrors"]
              and len(socket["frames"]) == socket["acks"] > 0, "Unconfirmed frames")
        position = opened["cursor"]
        for frame in socket["frames"]:
            check(position <= frame["sequence"] <= len(steps)
                  and frame["kind"] == ("heartbeat" if position == frame["sequence"] else "delta"),
                  "Out-of-order frame")
            position = frame["sequence"]
            frames += 1
        check(position == closed["cursor"], "Final acknowledgement mismatch")
    return dict(folder=folder.name, build=browser.get("build", "development"), events=len(steps),
                receipts=len(receipts), acknowledged=frames, session_events=len(sessions), head=head,
                archive_sha256=sha256(raw).hexdigest(), recovered=gap["recoveredEvents"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(audit(parser.parse_args().folder), sort_keys=True))
