"""Read a frozen report-coverage audit, without exposing the private underlying archives."""
from pathlib import Path

from data import nse_fo
from evidence.storage import digest

FILE = Path(__file__).with_name("nifty-reports-v1.json")
EXPECTED = "ae2ab57dd556b6cb1d4e656352142fb6964267967d9e1df2d0926056e0deb6d5"


def load():
    raw = FILE.read_bytes()
    if digest(raw) != EXPECTED:
        raise ValueError("Coverage artifact mismatch")
    result = nse_fo.Coverage.model_validate_json(raw)
    if digest(Path(nse_fo.__file__).read_bytes()) != result.parser_sha256:
        raise ValueError("Coverage parser changed")
    return result
