# Exact European option P&L bridge

The offline `qresearch.option_pnl_bridge` study uses the existing European
pricing kernel and two synthetic, pre-expiry states for the **same** contract.
It does not forecast market returns or infer a fill.

1. Reprice all 32 combinations of entry/exit spot, remaining time, IV, rate and
   dividend assumptions. The exact symmetric Shapley allocation averages each
   factor's incremental repricing across all introduction orders. The five
   contributions sum to the theoretical option-price change; interactions are
   shared, not asserted to be causal.
2. Add the change in (quoted midpoint minus theoretical value) to reconcile
   from theoretical to quoted midpoint P&L. Subtract the entry ask-to-mid
   difference, exit mid-to-bid difference and both fees. The resulting figure
   equals the one-lot bid-side minus ask-side price change scaled once by
   lots, lot size and multiplier. Report additional adverse ticks separately;
   an adverse exit price cannot go below zero.
3. Show local delta, quadratic gamma, calendar theta, vega and rho attribution
   as an approximation with an explicit residual. Lambda is signed delta
   times spot divided by the disclosed premium denominator (market mid or
   model). Model lambda is withheld when the model premium is below one tick.

From `apps/engine`:

```sh
python -B -m qresearch.option_pnl_bridge --example > option-bridge.json
python -B -m qresearch.option_pnl_bridge --verify option-bridge.json
python -B -m pytest -q tests/test_option_pnl_bridge.py
```

The example is synthetic: 65 units, ₹715 quote-side gross, ₹675 net of
modeled fees, and ₹668.50 after one additional adverse tick per side. The
numbers certify accounting, not trade quality or expected returns. Source
hashes and exact inputs are included; use the same implementation and runtime
when checking the artifact. No provider access, recommendation, margin,
settlement or live execution is included.
