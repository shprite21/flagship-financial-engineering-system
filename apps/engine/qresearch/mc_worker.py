"""Build and supervise the optional Linux/WSL Monte Carlo executable."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[3]
LAB = ROOT / "research/labs/cuda-pricing"
INSTALL = ROOT / ".data/mc-pricing"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_identity():
    expected = json.loads((LAB / "source-hashes.json").read_text())
    if any(sha(LAB / name) != value for name, value in expected.items()):
        raise ValueError("Retained pricing sources differ from their recorded hashes")
    return expected


def build(cuda, architecture):
    sources = source_identity()
    INSTALL.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="build-") as folder:
        args = ["cmake", "-S", str(LAB), "-B", folder, "-DCMAKE_BUILD_TYPE=Release",
                "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", "-DMC_ENABLE_CUDA=" + ("ON" if cuda else "OFF")]
        if cuda:
            args.append("-DCMAKE_CUDA_ARCHITECTURES=" + architecture)
            nvcc = shutil.which("nvcc") or "/usr/local/cuda/bin/nvcc"
            args.append("-DCMAKE_CUDA_COMPILER=" + nvcc)
        subprocess.run(args, check=True)
        subprocess.run(["cmake", "--build", folder, "--parallel", "4"], check=True)
        subprocess.run(["ctest", "--test-dir", folder, "--output-on-failure"], check=True)
        binary = Path(folder) / "mc_benchmark"
        metadata = dict(source_sha256=sources, binary_sha256=sha(binary), cuda=cuda,
                        architecture=architecture if cuda else None, build_platform=platform.platform(),
                        compile_commands=json.loads((Path(folder) / "compile_commands.json").read_text()))
        compiler = next(line.split("=", 1)[1] for line in (Path(folder) / "CMakeCache.txt").read_text().splitlines()
                        if line.startswith("CMAKE_CXX_COMPILER:FILEPATH="))
        metadata["compiler"] = subprocess.check_output([compiler, "--version"], text=True).splitlines()[0]
        if cuda:
            metadata["toolkit"] = subprocess.check_output([nvcc, "--version"], text=True).strip()
        # Publish a complete build before replacing the pointer used by new jobs.
        target = Path(tempfile.mkdtemp(prefix="worker-", dir=INSTALL))
        shutil.copy2(binary, target / binary.name)
        (target / "build.json").write_text(json.dumps(metadata))
        pointer = target / "activate"
        pointer.write_text(target.name)
        os.replace(pointer, INSTALL / "active")


def run(worker, job, args):
    binary = INSTALL / worker / "mc_benchmark"
    directory = INSTALL / job
    # The controller removes this per-job directory on cancellation or timeout,
    # including when Windows terminates its wsl.exe client before the Linux child.
    with subprocess.Popen([str(binary), *args], cwd=directory) as child:
        deadline = time.monotonic() + 60
        try:
            while child.poll() is None:
                if not directory.exists() or time.monotonic() >= deadline:
                    raise TimeoutError("Pricing worker stopped or exceeded its time limit")
                time.sleep(.02)
            if child.returncode:
                raise SystemExit(child.returncode)
        finally:
            if child.poll() is None:
                child.kill()
    if args[args.index("--backend") + 1] != "cpu":
        smi = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
        info = subprocess.check_output([smi, "--query-gpu=index,name,driver_version,uuid",
                                        "--format=csv,noheader"], text=True, timeout=5)
        (directory / "devices.txt").write_text(info.strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("build")
    setup.add_argument("--cpu-only", action="store_true")
    setup.add_argument("--architecture", default="native")
    execute = commands.add_parser("run")
    execute.add_argument("worker")
    execute.add_argument("job")
    execute.add_argument("arguments", nargs=argparse.REMAINDER)
    config = parser.parse_args()
    if config.command == "build":
        build(not config.cpu_only, config.architecture)
    else:
        run(config.worker, config.job, config.arguments)
