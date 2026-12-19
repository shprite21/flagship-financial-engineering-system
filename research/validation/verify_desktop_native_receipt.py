"""Check local native synthetic-preview receipts. Never starts Windows programs."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import zlib

PNG = b"\x89PNG\r\n\x1a\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def bounded(root, name, cap):
    p = root / name
    info = p.lstat()
    require(stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024,
            "Capture or receipt must be an ordinary file")
    with p.open("rb") as stream:
        data = stream.read(cap + 1)
    require(len(data) <= cap, "Oversized native evidence")
    return data


def folder(root, name):
    child = root / name
    info = child.lstat()
    require(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024,
            "Profile must be an ordinary local directory")
    return child


def pattern(s, regex):
    return isinstance(s, str) and re.fullmatch(regex, s)


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def record(root, name, keys):
    def unique(seq):
        obj = dict(seq)
        require(len(obj) == len(seq), "Duplicate receipt fields")
        return obj

    raw = bounded(root, name, 65536)
    item = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(item, dict) and set(item) == set(keys.split()), "Unexpected receipt fields")
    return item, checksum(raw)


def between(n, a, b):
    return type(n) is int and a <= n <= b


def image(root, name):
    data = bounded(root, name, 16 * 1024**2)
    require(data.startswith(PNG), "Invalid PNG header")
    i, shape, pixels, done = len(PNG), None, False, False
    while i + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, i)
        end = i + 8 + size
        require(end + 4 <= len(data), "Truncated PNG")
        require(zlib.crc32(data[i + 4:end]) == struct.unpack_from(">I", data, end)[0],
                "Invalid PNG checksum")
        if i == len(PNG):
            require(kind == b"IHDR" and size == 13, "Missing dimension header")
            shape = struct.unpack_from(">II", data, i + 8)
            require(128 <= shape[0] <= 8192 and 96 <= shape[1] <= 8192, "Invalid dimensions")
        else:
            require(kind != b"IHDR", "Duplicate dimension header")
        i = end + 4
        pixels |= kind == b"IDAT" and size > 0
        if kind == b"IEND":
            done = i == len(data) and size == 0
            break
    require(shape and pixels and done, "Incomplete PNG capture")
    return dict(dimensions=shape, sha256=checksum(data))


def verify(root, run_id, build, exit_code):
    require(pattern(run_id, r"[a-f0-9]{32}"), "Invalid native check ID")
    require(pattern(build, r"[0-9A-Za-z_-]{1,128}"), "Invalid expected build")
    require(between(exit_code, 0, 0), "Native process did not report exit 0")
    run = folder(root, "desktop-run-" + run_id)
    native, nh = record(run, "result.json",
        "mode execution build runtime result stage firstPaintMs elapsedMs profile enginePid peakBytes")
    require(native["mode"] == "synthetic" and native["execution"] == "disabled" and
            native["build"] == build and native["result"] == "verified" and native["stage"] == "shutdown",
            "Native run did not report matching synthetic success")
    require(pattern(native["runtime"], r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}"), "Invalid WebView2 version")
    require(between(native["elapsedMs"], 1, 360000) and
            between(native["firstPaintMs"], 1, native["elapsedMs"]) and
            between(native["peakBytes"], 1, 2**48), "Invalid native measurements")
    name = native["profile"]
    require(pattern(name, r"monument-preview-[A-Za-z0-9]{6}"), "Invalid service profile")
    service = folder(root, name)
    ready, rh = record(service, "desktop-ready.json",
        "protocol build pid profile mode execution port callback enginePort enginePid readyMs")
    close, ch = record(service, "desktop-closed.json",
        "protocol build pid outcome durationMs drainMs nodePeakKiB cpuMicroseconds")
    require(ready["profile"] == name and ready["mode"] == "synthetic" and ready["execution"] == "disabled" and
            close["outcome"] == "owner-stopped" and all(r["build"] == build and
            between(r["protocol"], 1, 1) for r in (ready, close)), "Service scope or shutdown mismatch")
    ids = [ready["pid"], close["pid"], ready["enginePid"], native["enginePid"]]
    require(all(between(k, 1, 2**31 - 1) for k in ids) and ids[0] == ids[1] and ids[2] == ids[3] and
            ids[0] != ids[2], "Native and service process identity mismatch")
    ports = [ready[k] for k in ("port", "callback", "enginePort")]
    require(all(between(p, 1, 65535) for p in ports) and len(set(ports)) == 3, "Loopback port conflict")
    cpu = close["cpuMicroseconds"]
    require(between(close["durationMs"], 1, 360000) and between(ready["readyMs"], 0, close["durationMs"]) and
            between(close["drainMs"], 0, close["durationMs"]) and between(close["nodePeakKiB"], 1, 2**40) and
            isinstance(cpu, dict) and set(cpu) == {"user", "system"} and
            all(between(v, 0, 2**50) for v in cpu.values()), "Invalid service measurements")
    frames = {key: image(run, key + ".png") for key in ("monument", "fes")}
    require(frames["monument"]["sha256"] != frames["fes"]["sha256"], "Duplicate workspace capture")
    return dict(classification="local-native-receipt-consistency", verified=True, execution="disabled",
                transport_only=True, interactive_install_verified=False, trust_verified_by_reader=False,
                build=build, run_id=run_id, webview2_version=native["runtime"], frames=frames,
                reported_first_paint_ms=native["firstPaintMs"], reported_elapsed_ms=native["elapsedMs"],
                receipt_hashes={"native": nh, "ready": rh, "closed": ch})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("verification_root", type=Path)
    p.add_argument("--id", required=True)
    p.add_argument("--build", required=True)
    p.add_argument("--exit-code", type=int, required=True)
    args = p.parse_args()
    try:
        print(json.dumps(verify(args.verification_root, args.id, args.build, args.exit_code), sort_keys=True))
    except (OSError, ValueError, struct.error) as exc:
        p.error(str(exc))
