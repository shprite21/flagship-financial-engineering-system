# Normalize a multi-asset market panel

The `history-normalize` research action takes archived closing observations and a decision calendar and produces the same frozen `quant_dataset` used by the risk and portfolio workbenches. Use it when instruments have different providers, quotation currencies or return conventions. In the advanced workbench, paste a payload in **Advanced specification · JSON**. The selected history remains local and the action makes no network request.

## Inputs

| Field | Meaning |
|---|---|
| `currency`, `assets` | Three-letter output currency and the ordered output symbols. FX translation legs may be supplied separately. |
| `calendar_note`, `grid_csv` | Source of the common session schedule, exchange timezone and decision cutoff. Supply `session,decision_at` in increasing order. Each source must cover every requested session. Explicit offsets account for daylight saving and early closes. |
| `instruments[].symbol` | Distinct short symbol. Each instrument has an ordered list of at most three `providers`. |
| `providers[].terms` | Canonical security ID, asset kind, quote currency, session calendar, basis and mode. FX additionally requires `fx_base`. Candidate providers must attest identical economic terms. |
| `providers[].source_note`, `source_url`, `provider`, `capture_at` | Describe the provider, quotation units, action coverage and timestamps. A public attribution URL is optional. Capture time is the UTC-offset timestamp at which the selected source archive was obtained. |
| `providers[].csv` | Six required columns in order: `session,observed_at,available_at,close,split_ratio,cash_dividend`. Supply 1 and 0 explicitly on ordinary dates. |
| `fx_rates` | Map each foreign quote currency to an input FX symbol. `fx_base=EUR, currency=USD` quotes USD per EUR. Its inverse is also supported. Each leg must describe the same valuation basis and data mode throughout its history. |
| `view`, `as_of_utc` | `session_as_of` selects the latest revision available by each decision. `as_of_capture` takes the latest revision in the supplied archive through the specified common cutoff, between the last decision and each source capture. |
| `fallback` | The default `disabled` uses one source per instrument. Explicit `complete_series` tries the given order and uses the first provider that covers every session. |

The accepted asset kinds are `equity`, `etf`, `index`, `fx`, `commodity_spot`, `commodity_index`, `crypto`, `bond_price_index` and `fund_nav`. Inputs are positive quoted prices or index levels. Yields in percent, futures with possible negative prices, carry accruals and option-chain records require their own models. FX spot levels exclude interest differentials. A USD/JPY conversion leg denotes JPY per USD if USD is `fx_base`. A bond price index may exclude coupons. Label distribution coverage in `source_note`.

The mode is `historical`, `delayed_snapshot`, `synthetic` or `simulated`. A delayed snapshot must still have a completed observation, explicit publication instant and capture time. The two generated modes both set the legacy `synthetic` flag and retain their separate labels in the dataset. A real-time quote stream belongs to a separate provider service. The archive accepts a single mode across all legs.

## Timing, returns and interpretation

For observation date `t`, `observed_at` is the closing mark and `available_at` is the earliest evidenced time that particular revision was available. Later reissues of the same close require their own availability instants. In a session-as-of panel an earlier row stays frozen when a later revision arrives. A file downloaded today usually establishes today’s availability only. To make a retrospective chart, use the common-vintage view. To reproduce a causal signal, use independently archived release times. Revisions to earlier cash entitlements and fully restated accounting require a transaction ledger.

For a raw equity, ETF or fund with closing price $P_t$, split ratio $s_t$ in new units per old unit and ex-date distribution $D_t$ per **post-split** unit, the local index starts at the first close. One prior unit has gross return $s_t(P_t+D_t)/P_{t-1}$. The convention reinvests distributions at the same closing mark, without costs or withholding. An initial-date distribution belongs to the prior holder. The calculation preserves economic returns across splits. Its levels after an action are units of hypothetical reinvested wealth. Pay-date settlement, fractional entitlement evidence and actual investor cash flows belong in the personal ledger. A raw source with an action on an omitted intermediate session is rejected.

The other bases are `price_only`, `adjusted_total_return` and `total_return_index`. All accept separate action columns of exactly 1 and 0. A vendor’s back-adjusted history must use the common-vintage view because successive snapshots can express an earlier price on different split bases. A source-declared total-return index must use a consistent index unit and base through the sample. Level conversion multiplies by output-currency units per local unit, or divides by the inverse quote. For a local stock gaining 5% while the local currency loses 10%, the output-currency gross return is $1.05 \times 0.90=0.945$.

No missing close, FX rate or unpublished revision is carried forward. A late quote can disqualify one provider. Fallback selects a complete series without stitching daily bars, and the receipt retains candidate order, source hashes, captures, coverage and rejection counts. Selecting a backup because of a gap later in the full input window is retrospective. The dataset records `decision_time_eligible=false` in that case and for common-vintage panels. A researcher can subsequently predeclare a specific provider for an independently frozen evaluation.

The availability table retains every chosen close and publication instant. Asynchronous closes may be suitable for descriptive daily research, but can distort covariance. Whole-share execution eligibility requires aligned closes, chronological information, equity or ETF units in panel currency and a raw, action-covered series with no intervening actions. Delays past a subsequent closing mark, currency legs, fund units and normalized indices are recorded as limitations. Eligibility describes the input units and clock. It does not establish liquidity or broker execution.

## Reproduce a synthetic conversion

From `apps/engine`, the following Python example generates an advanced specification and runs the same calculation offline. The forty dates form a deliberately artificial calendar.

```python
from datetime import date, timedelta
import json
from qresearch.market_panel import MarketPanelConfig, normalize_panel

days = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(40)]
def series(symbol, kind, quote, values, basis, fx_base=None):
    rows = ["session,observed_at,available_at,close,split_ratio,cash_dividend"]
    rows += [f"{d},{d}T15:00Z,{d}T15:05Z,{p},{s},{div}"
             for d, (p, s, div) in zip(days, values)]
    terms = dict(instrument_id=symbol, asset_kind=kind, currency=quote, basis=basis,
                 calendar="Artificial daily grid", mode="synthetic", fx_base=fx_base)
    return dict(symbol=symbol, providers=[dict(provider="fixture", terms=terms,
                capture_at="2024-03-01T00:00Z", source_note="Deterministic arithmetic fixture",
                csv="\n".join(rows))])

asset = series("UNIT", "equity", "EUR", [(100, 1, 0), (49, 2, 1)] + [(49, 1, 0)]*38, "raw_actions")
fx = series("EURUSD", "fx", "USD", [(1.25, 1, 0)]*40, "price_only", fx_base="EUR")
spec = dict(currency="USD", assets=["UNIT"], instruments=[asset, fx], fx_rates={"EUR": "EURUSD"},
            calendar_note="Artificial common closing grid for offline arithmetic validation",
            grid_csv="session,decision_at\n"+"\n".join(f"{d},{d}T16:00Z" for d in days))
print(json.dumps(spec))
history = normalize_panel(MarketPanelConfig.model_validate(spec))
assert history["results"]["History"]["observations"][1]["UNIT"] == 125
```

The first USD mark is 125. The next close combines two post-split units at EUR 49 and EUR 1 per-unit cash, for the same USD value. The tests also reverse the FX quote, perturb future marks, introduce a later revision, remove a session, reject mixed data modes and replay through the standard history reader. [Numerical and provenance tests](../apps/engine/tests/test_market_panel.py)
