# Public replay input

The [Kenneth R. French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) publishes daily returns for five US industry portfolios. The provider [describes how the portfolios are formed](https://mba.tuck.dartmouth.edu/PAGES/FACULTY/KEN.FRENCH/Data_Library/det_5_ind_port.html). The Data Library allows academic-style summaries, charts and figures and forbids redistribution of its underlying data. These are research portfolio returns, not individual equity prices, historical fills, or an NSE dataset.

Install Python 3.12; the input utility has no third-party dependency. From the repository root, choose a fresh directory **outside** this checkout and run:

```sh
python research/public-replay/french5.py fetch --out /path/outside/fes/public-cache
python research/public-replay/french5.py inspect /path/to/5_Industry_Portfolios_daily_CSV.zip
python -B -m unittest discover -s research/public-replay -v
```

On Windows, substitute an external path such as `C:\research\fes-public-cache` in the same Python commands. The built-in pin matches the reviewed October 2026 CRSP vintage, `5c06d24b3212e57f38428a2abf2869fcf61f674026b76faeba5f3c8ac8c3afa9`. The official download's first value-weighted daily table was verified: 26,360 rows from July 1, 1926 through October 30, 2026, five series in percent, no missing-sentinel cells in that table. The download writes original bytes and an adjacent metadata receipt into a digest-named folder, refusing to overwrite a previous copy. Inspection doesn't set a receipt timestamp retroactively.

The provider refreshes the full history. If the canonical URL returns another vintage the command fails closed. To inspect a new vintage explicitly, use `--allow-new-vintage` on either command or `--sha256` with its independently verified digest. Keep raw ZIPs out of Git; publish only analysis, provenance, and aggregate results. Use the exact older ZIP for exact-byte reproduction; if unavailable the earlier release is not reproduced. The public proxy does not replace the private price panel for the original published HMM and 25-symbol risk results.
