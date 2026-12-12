"""Plot actual benchmark CSV rows; never substitute estimated measurements."""
import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--output", type=Path, default=Path("results/plots"))
    args = parser.parse_args()
    groups = defaultdict(list)
    parameter_sets = set()
    with args.csv.open(newline="", encoding="utf-8-sig") as source:
        for row in csv.DictReader(source):
            parameter_sets.add(tuple(row[key] for key in ("spot", "strike", "rate", "volatility", "maturity")))
            groups[(row["backend"], int(row["samples"]))].append(row)
    if not groups:
        parser.error("CSV has no measurements")
    if len(parameter_sets) != 1:
        parser.error("Use one option parameter set per input file")
    args.output.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False})
    colors = {"cpu": "#2563eb", "gpu": "#059669"}
    summary = {}
    for key, rows in groups.items():
        summary[key] = {
            "total": median(float(r["total_ms"]) for r in rows),
            "kernel": median(float(r["kernel_ms"]) for r in rows) if key[0] == "gpu" else None,
            "rmse": math.sqrt(sum(float(r["abs_error"]) ** 2 for r in rows) / len(rows)),
            "se": math.sqrt(sum(float(r["standard_error"]) ** 2 for r in rows) / len(rows)),
            "coverage": sum(float(r["ci_low"]) <= float(r["black_scholes"]) <= float(r["ci_high"]) for r in rows) / len(rows),
        }

    fig, ax = plt.subplots(figsize=(8, 5), layout="constrained")
    for backend in ("cpu", "gpu"):
        sizes = sorted(n for b, n in groups if b == backend)
        if not sizes:
            continue
        ax.loglog(sizes, [summary[backend, n]["total"] for n in sizes], "o-", color=colors[backend], label=f"{backend.upper()} total")
        if backend == "gpu":
            ax.loglog(sizes, [summary[backend, n]["kernel"] for n in sizes], "s--", color="#9333ea", label="GPU kernels only")
    ax.set(xlabel="Number of simulations", ylabel="Median runtime (ms)", title="Monte Carlo option pricing: measured runtime")
    ax.grid(True, which="both", alpha=0.2)
    ax.legend()
    fig.savefig(args.output / "runtime.png", dpi=180)
    plt.close(fig)

    common = sorted(n for b, n in groups if b == "cpu" and ("gpu", n) in groups)
    if common:
        fig, ax = plt.subplots(figsize=(8, 5), layout="constrained")
        speeds = [summary["cpu", n]["total"] / summary["gpu", n]["total"] for n in common]
        ax.semilogx(common, speeds, "o-", color="#059669")
        ax.axhline(1, color="gray", linestyle="--", label="Equal runtime")
        for n, speed in zip(common, speeds):
            ax.annotate(f"{speed:.2f}x", (n, speed), xytext=(0, 9), textcoords="offset points", ha="center")
        ax.margins(y=0.2)
        ax.set(xlabel="Number of simulations", ylabel="CPU median / GPU total median", title="GPU speedup including allocation and transfer")
        ax.grid(True, alpha=0.2)
        ax.legend()
        fig.savefig(args.output / "speedup.png", dpi=180)
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 5), layout="constrained")
    for backend in ("cpu", "gpu"):
        sizes = sorted(n for b, n in groups if b == backend)
        if not sizes:
            continue
        # Zero errors cannot appear on a logarithmic axis; mask instead of inventing a value.
        for metric, style, label in (("rmse", "o-", "RMSE across trials"), ("se", "--", "RMS estimated SE")):
            values = [summary[backend, n][metric] or float("nan") for n in sizes]
            ax.loglog(sizes, values, style, color=colors[backend], label=f"{backend.upper()} {label}")
    ax.set(xlabel="Number of simulations", ylabel="Option price error", title="Accuracy relative to Black–Scholes")
    ax.grid(True, which="both", alpha=0.2)
    ax.legend(fontsize=9)
    fig.savefig(args.output / "accuracy.png", dpi=180)
    plt.close(fig)

    with (args.output / "summary.csv").open("w", newline="", encoding="utf-8") as target:
        writer = csv.writer(target)
        writer.writerow(["backend", "samples", "median_total_ms", "median_kernel_ms", "rmse", "rms_standard_error", "ci_coverage", "trials"])
        for (backend, n), values in sorted(summary.items()):
            writer.writerow([backend, n, values["total"], values["kernel"], values["rmse"], values["se"], values["coverage"], len(groups[backend, n])])
    print(f"Saved plots and summary to {args.output.resolve()}")


if __name__ == "__main__":
    main()
