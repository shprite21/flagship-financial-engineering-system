"""Rerun the frozen policy under another runtime without reselecting parameters."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pydantic

from study import encode, validate


def rebind_runtime(freeze):
    original = freeze["body"]
    if sha256(encode(original)).hexdigest() != freeze["digest"]:
        raise ValueError("Original freeze digest mismatch")
    body = original | {"numpy": np.__version__, "python": sys.version.split()[0]}
    return {"body": body, "digest": sha256(encode(body)).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("freeze", type=Path)
    args = parser.parse_args()
    original = json.loads(args.freeze.read_text(encoding="utf-8"))
    rebased = rebind_runtime(original)
    result = validate(rebased)
    result.update(original_freeze_sha256=original["digest"],
                  original_runtime={k: original["body"][k] for k in ("numpy", "python")},
                  execution_runtime={"numpy": np.__version__, "python": sys.version.split()[0],
                                     "pydantic": pydantic.__version__}, development_reselected=False)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
