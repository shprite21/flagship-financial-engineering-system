"""Independent static and browser receipts for the checkout desktop. Never executes a PE."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / "outputs/verification"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest().upper()


def read(folder, name):
    return json.loads((folder / name).read_bytes())


def check_pe(raw):
    require(raw[:2] == b"MZ", "Missing DOS header")
    offset = struct.unpack_from("<I", raw, 0x3c)[0]
    require(raw[offset:offset+4] == b"PE\x00\x00", "Missing PE header")
    require(struct.unpack_from("<H", raw, offset+4)[0] == 0x8664, "Expected AMD64")
    optional = offset + 24
    require(struct.unpack_from("<H", raw, optional)[0] == 0x20b, "Expected PE32+")
    require(struct.unpack_from("<H", raw, optional+68)[0] == 2, "Expected windowed subsystem")
    cli, length = struct.unpack_from("<II", raw, optional + 112 + 14 * 8)
    require(cli and length >= 72, "Missing CLR descriptor")


def compare(first, second):
    require(first.resolve() != second.resolve(), "Need independent folders")
    a = read(first, "build.json")
    expected = {"FES.exe", "Build.cs", "LICENSE.txt", "WebView2Loader.dll", "runtime.json",
                "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"}
    require(set(a["files"]) == expected, "Package inventory differs")
    for file in sorted(expected | {"build.json"}):
        data = (first/file).read_bytes()
        require(data == (second/file).read_bytes(), "Nonreproducible output " + file)
        if file != "build.json":
            require(sha(data) == a["files"][file], "Output hash mismatch")
    exe = (first/"FES.exe").read_bytes()
    check_pe(exe)
    runtime = read(first, "runtime.json")
    required = {"apps/web/scripts/desktop-service.mjs", "apps/web/scripts/serve-built.mjs",
                "apps/gateway/server.mjs", "apps/engine/serve.py", "apps/engine/requirements.lock.txt",
                "apps/engine/monument/api.py", "apps/web/dist/client/monument.png"}
    require(required.issubset(runtime), "Missing required runtime input")
    require(a["files"]["runtime.json"].encode("utf-16le") in exe, "Unbound runtime manifest")
    site = {p.relative_to(ROOT).as_posix() for p in (ROOT/"apps/web/dist").rglob("*") if p.is_file()}
    require(site == {f for f in runtime if f.startswith("apps/web/dist/")}, "Site coverage differs")
    for rel, digest in runtime.items():
        path = (ROOT / rel).resolve(strict=True)
        require(path.is_relative_to(ROOT/"apps") and sha(path.read_bytes()) == digest, "Stale source or site")
    require(a["build"] == (ROOT/"apps/web/dist/server/BUILD_ID").read_text().strip(), "Wrong site")
    return dict(build=a["build"], exe=sha(exe), bytes=len(exe), manifest=a["files"]["runtime.json"],
                runtime_files=len(runtime), site_files=len(site), signature_reported=a["signature"],
                native_launch_verified=False)


def session(folder, build):
    proof = read(folder/"browser", "verification.json")
    ready = read(folder, "desktop-ready.json")
    close = read(folder, "desktop-closed.json")
    require(ready["profile"] == folder.name and ready["build"] == build and
            all(proof.get(k) == v for k, v in ready.items()), "Readiness mismatch")
    require(ready["execution"] == "disabled" and ready["mode"] == "synthetic" and
            close["outcome"] == "owner-stopped" and proof["close"] == close and
            close["pid"] == ready["pid"] and close["build"] == build, "Unexpected lifecycle")
    require(proof["streamClosed"] and proof["portsClosed"] and proof["errors"] == []
            and proof["refused"] == [], "Desktop service regression")
    require(len({ready[k] for k in ("port","callback","enginePort")}) == 3, "Port conflict")
    require(sha((ROOT/"apps/web/public/monument.png").read_bytes()) == proof["logo"].upper(),
            "Wrong Monument image")
    for file in ("monument.png", "fes.png"):
        raw = (folder/"browser"/file).read_bytes()
        require(raw[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II",raw[16:24]) == (1440,900),
                "Missing browser frame")
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", nargs=2, type=Path)
    parser.add_argument("--sessions", nargs=2, type=Path, required=True)
    args = parser.parse_args()
    result = compare(*args.builds)
    sessions = [session(path, result["build"]) for path in args.sessions]
    require(len({s["profile"] for s in sessions}) == 2 and len({s["id"] for s in sessions}) == 1,
            "Expected independent profiles and identical snapshot")
    require({"firstFes" in s["timings"] for s in sessions} == {True,False}, "Missing entry direction")
    result.update(snapshot=sessions[0]["id"], browser_profiles=[s["profile"] for s in sessions])
    print(json.dumps(result,sort_keys=True))
