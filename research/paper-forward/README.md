# Private forward NAV benchmark

An offline CLI for one preregistered long-only allocation to a published
INR NAV proxy, compared both with non-interest cash and a fixed hypothetical
cost haircut. The entry decision is frozen before the entry valuation day.
A later observation of an exact dated published NAV starts the **proxy**
allocation; the exact planned terminal NAV marks it. NAVs are not orders,
fills, units received or redemptions. No actual connectivity exists, no
inference follows from one path, and the haircut is not a broker or fund
fee. Personal charges and taxes are not modeled.

No real study files, dates, instrument/issuer selection, capital, NAVs,
account state or results ship with the tool. Owner, keep your protocol,
starting checkpoint, receipt evidence, console reports and SQLite database
in a private location **outside the repository**. Only enter a contemporaneous
observation from a source you may use. The program never contacts that source.
An observation records a local UTC receipt and operator attestation, not
issuer-authenticated publication or a trusted timestamp.

## Run from `apps/engine`

Set your shell variables to private paths. If you have an existing frozen
protocol, use it unchanged and skip `freeze`.

```bash
python -m monument.paper_forward freeze --spec "$SPEC" --protocol "$PROTOCOL"
python -m monument.paper_forward start --protocol "$PROTOCOL" --store "$STORE" > "$ORIGIN"
python -m monument.paper_forward status --protocol "$PROTOCOL" --store "$STORE"
python -m monument.paper_forward capture --protocol "$PROTOCOL" --store "$STORE" \
  --phase entry --valuation-date "$EXACT_VALUATION_DATE" --nav "$PUBLISHED_NAV" \
  --attest-current-issuer-page
```

The new-registration `--spec` object supplies `schema` as
`monument-forward-nav-v1`, `classification` as
`private-educational-forward-proxy`, `execution` as `disabled`, and the
following fields:

- Nonempty text: `strategy`, `instrument`, `source_method`, `capture_clock`,
  `counterfactual`, `estimator`, and `omissions`.
- `source`: public HTTPS issuer page, no credentials.
- `capital_inr`: positive INR amount as a string with exactly two decimals.
  `haircut_per_leg_bps`: integer basis points from 0 through 9,999.
- `windows`: exactly `entry` and `terminal`. Each has an ISO `valuation_date`,
  canonical microsecond UTC `opens_utc` and `closes_exclusive_utc`. In this
  INR implementation, windows begin on their valuation date in IST. Each
  window is at most 24 hours, and the entry window precedes the terminal
  one without overlap. Do not supply `registered_at_utc`; the CLI records it
  from its current clock before the entry valuation day.

The capture command takes the exact date and four-decimal value from the
current issuer page, within the respective observation window. For the final
mark use `--phase terminal`. If the displayed date or selected plan cannot
be confirmed, leave the observation empty. The first receipt is immutable.
Identical retries are no-ops during the window. Late receipts, stale dates,
conflicting values and a terminal mark without an entry are refused. A
missed entry stays cash-only; a missed terminal mark remains unpriced
and produces no terminal P&L.

Before the first observation window opens, the originally recorded empty
status can be materialized into a fresh empty location without rewriting
the registration:

```bash
python -m monument.paper_forward restore-origin \
  --protocol "$PROTOCOL" --origin "$ORIGIN" --store "$FRESH_STORE"
```

Once that window opens, an empty origin cannot restore a potentially
incomplete history; use the original private registry or a SQLite backup
of it instead. Do not copy an actively written WAL database. Reports are
private outputs, not Git artifacts.

Tests use a fictional issuer and synthetic clocks/values:

```bash
python -m unittest discover -s tests -p test_monument_paper_forward.py
```
