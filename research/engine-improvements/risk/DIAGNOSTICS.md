# One-day portfolio risk: calibration, clustering and tail severity

Three questions now get separate answers: How often did VaR breach? Did hits
cluster even if the count looked right? Were realized excess losses consistent
with forecast ES given VaR? This is an offline extension of
[the unchanged predecessor](README.md). No production settings or defaults
changed. The added Student-t model is a fixed comparator, not a replacement.

## What the same archived industry proxy showed

- **2020–25 (1,508 sessions):** Plain Gaussian had 82 hits (5.44% versus 5%),
  and exact Kupiec coverage did not flag its count (p=.442). The historical
  hit order did show clustering: 14 hit→hit transitions and first-order exact
  independence p≈.000062. The first-order conditional coverage reference also
  flagged it (p=.0002). Count calibration alone missed that failure mode.
- **2026-01-02 through 2026-10-30 (209 reused sessions):** Same-filter Student-t
  and FHS .94 each had 11 hits (5.26%); same-filter Gaussian had 10 (4.78%)
  and the plain Gaussian had 6 (2.87%). Hit counts were too small for strong
  independence conclusions; these non-rejections are not passes. The plain
  Gaussian and FHS .90 were deliberately denied ES p-values because they
  had fewer than 10 hits. Other methods' ES moments remain conditional on
  VaR adequacy; for Student-t the mean was +$331 per $100,000 of notional.
- **Student-t did not improve the later comparison.** Its paired joint FZ0
  change versus the same-filter Gaussian was **+0.01387** (higher is worse),
  with 95% 5/20-session block intervals **[+0.00694,+0.02041]** and
  **[+0.00781,+0.01962]**. Change versus plain Gaussian was +0.00241
  with both intervals crossing zero. Its improvement versus the same-filter
  Gaussian in the earlier retrospective fold (−0.01357) did not carry into the
  later comparison. Report all arms; no model is promoted from this panel.

The [registered settings](DIAGNOSTICS-PROTOCOL.md) keep the fixed Student-t
shape and identical volatility/sampling controls. The ES test uses the mean
of an identification moment with centered contiguous blocks. It is **not**
a test of ES alone when VaR is wrong, or a regulatory ES backtest. All reported
p-values are individual, unadjusted diagnostics. Independence refers to
first-order clustering, not every possible dependence pattern. No result is
prospective, a replica of the private historical book, or proof of trading
benefit. See [Kupiec](https://fraser.stlouisfed.org/files/docs/publications/bog_feds/feds_1995-024.pdf),
[Christoffersen](https://users.ssc.wisc.edu/~behansen/718/Christoffersen1998.pdf)
and [Nolde–Ziegel](https://arxiv.org/abs/1608.05498) for the original test and
calibration concepts; the finite-reference and block implementation is
specified in this repository.

## Reproduce locally

Use the engine's pinned Python environment. Obtain the
[official daily archive](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/5_Industry_Portfolios_daily_CSV.zip)
at the October 2026 vintage. The current provider URL may return newer or
revised bytes: the CLI requires the exact archive fingerprint in the protocol,
rejects substitutions, and does not download or publish returns. Run from
the repository root with single-threaded BLAS (set both environment variables
using `$env:` in PowerShell):

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -B -m unittest discover -v -s research/engine-improvements/risk
python -B research/engine-improvements/risk/run_diagnostics.py --panel /path/to/french5.zip --out /path/to/new-diagnostics.json
python -B research/engine-improvements/risk/run_diagnostics.py --panel /path/to/french5.zip --verify research/engine-improvements/risk/observed-diagnostics.json
```

The [measured aggregate report](observed-diagnostics.json) identifies the
input, code, protocol and numerical runtime. Exact replay is checked on that
runtime; other platforms or dependency builds may differ in the last digits.
The tests independently enumerate binary placements on a small fixture, check
a matched-count clustered case, refuse misleading sparse or degenerate
inference, verify unchanged baseline forecasts and Student-t forecast
causality, and exercise the CLI's fail-closed input check.
