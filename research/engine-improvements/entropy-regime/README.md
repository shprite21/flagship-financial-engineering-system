# Adaptive entropy stoplight

Open **Advanced research → Run adaptive entropy stoplight**. Run the default changing-distribution fixture to see all three colors, choose the stationary fixture as a negative control, or choose **missing_close** for an explicit data gap. The result's latest color and eligibility appear beside the exact chart and observation ledger. Export **complete evidence** and run `python -m qresearch.replay <file.json>` from `apps/engine` with the recorded environment.

The experiment reuses the equal-weight mean log-return observable from the historical HMM workbench; it does not change HMM fit, forecast, allocation, or existing saved decisions. The stoplight measures how often five **observed** bins occur; it is distinct from entropy of probabilities assigned by a model to hidden states.

1. Divide the close-to-close equal-weight market log return by the RMS of the previous 20 complete returns. The current return never enters its own normalization.
2. Bin relative returns at −1.5, −0.5, +0.5, +1.5 prior RMS. Boundary ties go in the inner bin, so reversing every return reflects the bins without changing entropy. For the last 24 bins, calculate `-Σ p log(p) / log(5)`, ignoring zero counts in the sum. A single occupied bin gives zero; equal counts across all five give one.
3. Average eight consecutive raw estimates. Compare to the four percentiles of the **previous 100** smoothed estimates; only append the current estimate afterward. Green entry/exit use the 25th/40th percentiles; red exit/entry use the 60th/75th. Thresholds use linear interpolation, strict comparisons and yellow where the reference has no dispersion. The ledger includes the reference size and date range.
4. Require two consecutive proposals to change the confirmed state. A proposal that changes midway resets the count. Green pending deterioration drops eligibility immediately; pending improvement never grants it before confirmation. Yellow means hold for review; red means ineligible. Green means only that other research checks may proceed, never permission to submit an order.
5. The first close merely warms up. A missing close invalidates both incident returns, reinitializes the reference and cannot be replaced by a made-up bar. A zero prior scale clears all derived context and withholds classification until observations recover. Warming and unavailable are explicit noneligible states.

The full fixture is synthetic; weekdays are labels, not exchange sessions. The demonstration identifies no future direction, calibration or profitable regime. A persistent negative trend can have low entropy, and a stationary fixture can still switch colors because percentiles are relative to recent history. This cannot be connected to provider data, signal generation or execution through the action.

## Verify

From `apps/engine`:

```bash
python -B -m pytest -q tests/test_entropy_regime.py
```

The test covers the actual catalog, job queue, immutable export and exact replay, mirror symmetry, independent known-answer entropies, thresholds reconstructed without the current score, prefix invariance, confirmation, and missing data. For the automated desktop/mobile Evidence Workspace check, build `apps/web` first and run the smoke script from the repo root. Point `Q_ENGINE_PYTHON` to the prepared engine Python and `Q_PLAYWRIGHT_MODULE` to a Playwright module if not on the project's Node resolution path. Set `Q_E2E_BROWSER_PATH` to an installed Chromium executable, or use the default Chrome channel.

```bash
node research/engine-improvements/entropy-regime/verify-workbench.mjs
```
