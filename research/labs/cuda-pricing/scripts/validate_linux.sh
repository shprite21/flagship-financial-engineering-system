#!/usr/bin/env bash
# Run only inside an authorized Linux CUDA environment. Installs nothing.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH="/usr/local/cuda/bin:/usr/local/cuda-13.4/bin:$PATH"
# Allow WSL callers to put generated files in the Linux filesystem (for
# example, when the mounted Windows workspace has restricted permissions).
build_dir="${MC_BUILD_DIR:-build-linux}"
out="${MC_RESULTS_DIR:-results/linux}"
mkdir -p "$out"
for tool in cmake ctest nvcc compute-sanitizer python3; do
    command -v "$tool" >/dev/null || { echo "Missing required tool: $tool" >&2; exit 1; }
done
smi="$(command -v nvidia-smi || true)"
if [[ -z "$smi" && -x /usr/lib/wsl/lib/nvidia-smi ]]; then smi=/usr/lib/wsl/lib/nvidia-smi; fi
[[ -n "$smi" ]] || { echo 'nvidia-smi unavailable' >&2; exit 1; }
{
    date --iso-8601=seconds
    uname -a
    cat /etc/os-release
    lscpu
    nvcc --version
    c++ --version
    cmake --version
    "$smi"
} > "$out/environment.txt" 2>&1
cmake -S . -B "$build_dir" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=120 2>&1 | tee "$out/configure.log"
cmake --build "$build_dir" --parallel 2>&1 | tee "$out/build.log"
ctest --test-dir "$build_dir" --verbose --output-on-failure 2>&1 | tee "$out/tests.log"
for tool in memcheck racecheck synccheck initcheck; do
    extra=()
    if [[ "$tool" == memcheck ]]; then extra=(--leak-check full); fi
    compute-sanitizer --tool "$tool" "${extra[@]}" --error-exitcode 99 "$build_dir/mc_tests" --gpu 2>&1 | tee "$out/sanitizer-$tool.log"
done
# Device-wide utilization/memory snapshots; not per-kernel or per-process attribution.
"$smi" --query-gpu=timestamp,name,utilization.gpu,memory.used,memory.total --format=csv -lms 100 > "$out/gpu-telemetry.csv" 2> "$out/gpu-telemetry-errors.txt" &
monitor_pid=$!
cleanup() { kill "$monitor_pid" 2>/dev/null || true; wait "$monitor_pid" 2>/dev/null || true; }
trap cleanup EXIT
"$build_dir/mc_benchmark" --backend both --repeats 30 --csv "$out/benchmark.csv" 2>&1 | tee "$out/benchmark.log"
cleanup
trap - EXIT
python3 scripts/plot_results.py "$out/benchmark.csv" --output "$out/plots"
echo "Validation completed; inspect $out. Unsupported telemetry fields may be N/A."
