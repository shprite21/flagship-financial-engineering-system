# Monte Carlo pricing in the Flagship Financial Engineering System

Keep the native lab as an independent European call benchmark. Use its first FES integration to teach **time to a specified pricing accuracy**. The current Learning lab already has analytical prices, lattices, an implicit PDE, antithetic sampling and a control variate. The assignment contributes a plain Monte Carlo baseline, parallel reduction, uncertainty checks and measured hardware costs. [FES numerical methods](../../../apps/engine/qresearch/option_methods.py) · [Native implementation](src/pricing_cuda.cu)

## What the measurements say

The 29 October 2026 WSL2 study priced a one-year European call with spot and strike 100, rate 5%, volatility 20% and zero dividends. Its analytical price is 10.45058357 per share. The Ryzen 9 8940HX ran a single C++ thread. The RTX 5070 Laptop GPU ran the FP64 CUDA kernels. Each row summarizes 30 trials, seeds 42–71, after warmup. GPU total includes allocation, kernels, synchronization, result copy and resource cleanup within the pricing call. Starting a process, initializing a cold CUDA context and serving a terminal request cost additional time. [Environment](archive/2026-10-29/environment.txt) · [Trial records](archive/2026-10-29/benchmark.csv) · [Timing code](src/main.cpp)

| Terminal payoffs | CPU median ms | GPU total median ms | GPU kernel median ms | CPU / GPU total | Plain GPU price RMSE |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 0.1935 | 0.6079 | 0.0664 | 0.32× | 0.11004 |
| 100,000 | 1.9642 | 0.7262 | 0.1676 | 2.70× | 0.03893 |
| 1,000,000 | 19.9815 | 1.2682 | 0.6629 | 15.76× | 0.01732 |
| 10,000,000 | 197.3686 | 4.9296 | 4.0943 | 40.04× | 0.00399 |

At 10,000 payoffs, looking at kernel time alone reverses the backend decision. At ten million, the implementation returned 24 bytes of moments and explicitly allocated 27,672 bytes of device buffers. It generated terminal outcomes on the device and discarded them after aggregation. A request for full trajectories or empirical portfolio loss quantiles has different output and memory requirements. [GPU source](src/pricing_cuda.cu) · [Original summary with interval coverage](archive/2026-10-29/plots/summary.csv)

### Equal payoff budget in FES

On 5 December 2026 the FES estimator ran the same contract and seed labels at the two archived budgets within its evaluation-pair limit. RMSE measures the root mean squared distance of the 30 estimates from the analytical price, in currency per share. Each FES run spent 1,024 antithetic pairs fitting its control coefficient, then used independent evaluation pairs. Both reported FES estimates use those same evaluation observations. Each pair costs two payoffs. Equal seed labels across different generators do not imply matched shocks. [All 60 FES runs and source fingerprints](fes-comparison.json)

| Total payoffs including pilot | FES evaluation pairs | Plain GPU RMSE, archived | FES antithetic RMSE | FES antithetic + control RMSE |
| ---: | ---: | ---: | ---: | ---: |
| 10,000 | 3,976 | 0.11004 | 0.11958 | 0.02913 |
| 100,000 | 48,976 | 0.03893 | 0.03855 | 0.00804 |

At 100,000 payoffs the FES control estimate had about **4.8× lower observed RMSE** than the archived plain GPU estimate. This study measured equal payoff counts. Ranking implementations by time to reach, for example, 0.01 RMSE per share requires timing the FES estimator on the same machine and including its pilot and the whole request. One contract and 30 seeds give limited evidence about other strikes, maturities and tail payoffs.

## Learning experiment

1. Start with replication, discounting and a standard normal draw. Under constant risk-neutral GBM, draw the terminal stock directly as `S_T = S₀ exp((r − σ²/2)T + σ√T Z)`. For this European call, average `X = exp(−rT) max(S_T − K, 0)`. This exact terminal draw removes time-discretization error. The payoff still has sampling error.
2. Predict what happens to standard error when the sample count rises sixteenfold. For independent discounted payoffs, the estimated standard error is the sample standard deviation divided by √N. For antithetic sampling the independent observations are pair means. The archived GPU test measured an RMS standard-error ratio of 0.249 across 16 seeds versus the predicted 0.25. Across-seed RMSE and a single run's estimated standard error answer different questions. [CTest transcript](archive/2026-10-29/tests.log)
3. In **Learning lab → Experiment**, set the terms from the study and run the experiment. Expand **Compare analytical and numerical prices**, select Call, set seed 42 and enter 3,976 evaluation pairs. Compare the estimates and their standard errors. Repeat at 48,976 pairs. Explain how knowing that the expected discounted terminal share equals today's spot makes it a useful control. Record the prediction and interpretation in the learner's journal. The archived class benchmark is research evidence. Individual assessment comes from the learner's own dated work. [Learning workflow](../../../docs/learning-workstation.md)
4. For an independent check, use all 30 seeds and examine the error against the analytical value. A 95% interval describes repeated-sampling uncertainty under this model. A batch with no positive payoffs can report zero estimated error even for a call with a positive theoretical price. Include a rare-payoff case before extending the lesson to deep out-of-the-money contracts.

From `apps/engine`, run the comparison with the FES Python environment. It verifies the retained source and evidence hashes, checks every archived workload and seed, and calls the same Monte Carlo function used by the terminal. Its JSON includes each FES estimate and its standard error.

```powershell
.\.venv\Scripts\python.exe -m scripts.mc_pricing_study
```

## Live benchmark in FES

Open **Learning lab → Experiment → Benchmark Monte Carlo pricing**. Select NumPy alone or add native CPU, CUDA, or both. Run increasing payoff budgets and compare observed root mean squared error across seeds with the target in currency per share. The table identifies the fastest warm pricing call meeting that target among the tested workloads. The batch and browser timings include additional overhead. GPU routing is explicit.

The existing gateway submits `mc-pricing-benchmark` to the bounded Python research executor. The action reuses FES contract validation, analytical pricing and the control-variate estimator. Each method uses FP64. The native worker runs the retained C++17/cuRAND executable in a private per-job directory. It verifies binary and source fingerprints, enforces a timeout and rejects incomplete or inconsistent trial output. CUDA selection requires a working CUDA build and device. The control estimate appears for even budgets of 2,560–202,048, positive maturity up to five years and positive volatility up to 100%. Its timing includes the independent pilot. [Research action](../../../apps/engine/qresearch/mc_benchmark.py)

NumPy runs with the standard engine installation. To build the optional worker from the repository root in an equipped Linux environment, run `python3 apps/engine/qresearch/mc_worker.py build`. On this Windows workstation use `wsl -d Ubuntu-24.04 --exec python3 apps/engine/qresearch/mc_worker.py build --architecture 120` from the same root. Use `--cpu-only` for a native build without CUDA. Setup runs CTest before activating the executable under `.data/mc-pricing`. Preserve the installed build for exact replay.

Download the result for trial prices, estimated standard errors, timings, contract, RNG and build identity. From the engine environment use `python -m qresearch.replay <export.json>`. Replay reruns the numerical trials using the recorded build and compares their results. Timings are observations of the original run.

The 6 December 2026 browser check submitted an invalid budget, recovered with a valid request, ran NumPy, C++ CPU and CUDA, downloaded the artifact, replayed the numerical results exactly and checked the 390-pixel layout. For the one-year at-the-money call at 40% volatility and 5% interest, five seeds at 100,000 payoffs gave median warm times of 0.84 ms for plain CUDA and 1.97 ms for plain C++ CPU. Across both budgets no method reached the target RMSE of 0.01. Run the Learning lab browser harness with `Q_VERIFY_MC_CUDA=1` to repeat this workflow.

For a later path-dependent lesson, an arithmetic-average Asian call introduces a genuine reason to simulate intermediate prices. A discretely sampled geometric-average Asian contract can supply an analytical cross-check or control with the same monitoring dates. The native call kernel has no path state or early-exercise policy. The portfolio risk engine uses historical-return assumptions, correlated assets and tail order statistics. Its loss quantiles require more information than count, mean and variance. Reuse the parallel sampling and reduction techniques only after defining the destination model and required outputs. [Portfolio simulation](../../../apps/engine/qresearch/risk_simulation.py)

## Source retirement and reproduction

The nine CMake, header, source and test files matched both the original assignment and the existing FES manifest on 5 December 2026. The dated archive contains the original raw measurements, summary, plots, telemetry, environment, build, test and four Compute Sanitizer transcripts. The second manifest also covers the original reproduction scripts and plotting requirements. The assignment reports, original project notes and report-formatting script have a separate local copy under `.sources/cuda-pricing`, which Git ignores. [Native file hashes](source-hashes.json) · [Evidence and script hashes](archive/2026-10-29/sha256.json)

A fresh Release build from this FES directory passed all six CTest checks under Ubuntu 24.04 in WSL2 on 5 December 2026, including CPU pricing, GPU pricing, RNG checks and explicit GPU-unavailable handling. A second execution of the FES comparison reproduced all 60 saved estimates exactly in the recorded Python environment. The timing table and sanitizer transcripts come from the October run.

For CPU-only CMake commands, see the [lab index](../README.md). On a configured Linux CUDA machine, run `bash scripts/validate_linux.sh` from this directory to build, run CTest and the sanitizers, repeat the benchmark and draw plots. The historical script targets compute capability 12.0 and needs Matplotlib. Its default output is `results/linux`, separate from the dated archive. For a different GPU, configure CMake with its supported architecture. The original output files remain identifiable by their hashes after new experiments.
