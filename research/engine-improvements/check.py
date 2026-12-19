"""Run focused checks in isolated processes so study module names cannot collide."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
AREAS = ("regime", "cointegration", "market-making", "risk")


def main() -> None:
    for area in AREAS:
        folder = HERE / area
        if not list(folder.glob("test_*.py")):
            raise SystemExit(f"Missing focused tests for {area}")
        print(f"== {area} ==", flush=True)
        subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", str(folder)],
            cwd=HERE.parents[1],
            check=True,
        )


if __name__ == "__main__":
    main()
