"""Versioned, file-level ownership for the historical catalogue pipeline."""
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from evidence.storage import digest


# Conservative module boundaries, independent of which branch ran on a particular day.
# Orchestration, inputs and dependency pins affect every stage. A shared file belongs
# to every consumer. Anything else remains observable in the remainder fingerprint.
COMMON = {
    "research/component_sources.py", "research/pipeline.py", "research/workspace.py",
    "data/models.py", "requirements.lock.txt", "evidence/storage.py",
}
SHARED = {
    "strategies/base.py": ("signal", "sizing", "execution"),
    "strategies/library.py": ("signal", "sizing"),
    "strategies/utils.py": ("signal", "sizing"),
    "risk/__init__.py": ("risk", "execution"),
    "risk/costs.py": ("execution",),
}
PACKAGES = {
    "signal": ("strategies/",),
    "sizing": ("portfolio/", "regime_detection/"),
    "risk": ("risk/",),
    "execution": ("backtesting/",),
}


def component_sources(files: dict[str, str]) -> dict:
    required = COMMON | SHARED.keys() | {
        "strategies/momentum/core.py", "portfolio/weighting.py", "portfolio/allocation.py",
        "regime_detection/ensemble.py", "risk/management.py", "backtesting/engine.py",
    }
    missing = required - files.keys()
    if missing:
        raise ValueError(f"Incomplete component sources: {sorted(missing)}")
    groups = {stage: {} for stage in PACKAGES}
    remainder = {}
    for path, checksum in sorted(files.items()):
        owners = SHARED.get(path)
        if owners is None:
            owners = [s for s, prefixes in PACKAGES.items() if path in COMMON or path.startswith(prefixes)]
        if not owners:
            remainder[path] = checksum
        for stage in owners:
            groups[stage][path] = checksum
    return {
        "schema": 1,
        "other_sha256": digest(remainder),
        "stages": {stage: {"files": members, "sha256": digest({
            "schema": 1, "stage": stage, "files": members,
        })} for stage, members in groups.items()},
    }


def verify_component_archive(raw: bytes, provenance: dict) -> None:
    """Check the ordered engine fingerprint and all stage manifests without executing the snapshot."""
    if "component_sources" not in provenance:
        return
    engine = sha256()
    files = {}
    try:
        with ZipFile(BytesIO(raw)) as archive:
            for item in archive.infolist():
                if item.filename in files:
                    raise ValueError("Duplicate component source path")
                data = archive.read(item)
                engine.update(item.filename.encode())
                engine.update(data)
                files[item.filename] = sha256(data).hexdigest()
    except BadZipFile as exc:
        raise ValueError("Unreadable component source archive") from exc
    if (engine.hexdigest() != provenance.get("source_sha256")
            or digest(component_sources(files)) != digest(provenance["component_sources"])):
        raise ValueError("Component sources differ from the archived experiment")
