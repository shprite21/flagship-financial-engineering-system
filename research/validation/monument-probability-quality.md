# Audit the Monument Spot Forecast probabilities

This companion report compares the existing synthetic **Spot Forecast** rolling-variance, EWMA-variance and drift forecasts without training another model or changing forecast evidence. It replays each supplied scored review with the existing verifier, then emits a JSON report with input, model and report identities. It does not read brokerage data, promote a signal or write orders.

Open a synthetic replay in Monument, select **Spot Forecast**, reveal a maturity, then use **Export review**. From the checkout root, use the pinned FES Python environment:

    python -B research/validation/monument_probability_quality.py path/to/export.json

The input must be a canonical reviewed export from the matching engine, not a frozen book. The report rejects rehashed outcome alterations because the source evidence is reconstructed independently of the supplied outcomes.

## What the comparison means

- **Controls:** uniform class probability and add-one-smoothed class frequencies trained only on complete forward windows contained in the first 20 closes. Test origins begin after that cutoff; a subsequent reveal cannot change this control. The latter is unavailable below ten usable warmup labels. In the default complete replay, it is available at five minutes, not at longer horizons. No future observations or true-market prices enter filtering.
- **Identical targets:** each arm is scored against the same mature, usable targets *within a horizon*. Report separate warmup, missing-input, zero-variance and domain withholds, pending horizons and missing outcomes. No fallback silently substitutes for an unavailable comparison.
- **Scoring:** multiclass Brier sums the three squared probability errors; event log loss uses a floor of 1e-12 on the realized class, and the clipped count is explicitly reported. Lower is better. Deltas are candidate minus control. EWMA versus rolling changes the variance estimator; drift versus EWMA holds EWMA variance fixed and changes the mean model.
- **Reliability:** ten fixed probability bins per class show average issued probability and empirical frequency, with empty bins preserved and no aggregate calibration claim. Shared endpoints do not share a return interval; the nonoverlapping-window count is a conservative descriptive display, not an effective-sample estimator or proof of independence.
- **Boundary:** one deterministic synthetic path is not market evidence. No inferential ranking, calibration fit, threshold tuning, economic return or production validation follows from this report.
