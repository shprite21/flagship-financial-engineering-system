"""A frozen monthly-release teaching case. All prices, dates of release and values are illustrative."""
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from pydantic import Field

from .causal_signals import MacroPolicy, compare_macro_policies


class MacroExampleConfig(MacroPolicy):
    evaluation_start: str = Field("2024-02-01", min_length=10)
    evaluation_end: str = Field("2024-05-15", min_length=10)
    max_release_age: int = Field(45, ge=7, le=366)


def macro_release_example(config, cancel=lambda: False, progress=lambda *_: None):
    dates = pd.bdate_range("2024-02-01", "2024-05-16").strftime("%Y-%m-%d")
    prices = [dict(date=day, SYNTH_A=(10000+9*i+24*(i%7))/100,
                   SYNTH_B=(8000-3*i+41*(i%5))/100) for i,day in enumerate(dates)]
    # From left to right: reference month, publication day, published value.
    releases = [
        ("2023-11-01", "2023-12-11", 99.0), ("2023-12-01", "2024-01-10", 100.0),
        ("2024-01-01", "2024-02-12", 99.0), ("2024-01-01", "2024-02-26", 103.0),
        ("2024-02-01", "2024-03-11", None), ("2024-02-01", "2024-03-20", 104.0),
        ("2024-04-01", "2024-05-10", 101.0),
    ]
    vintages = {}
    for period, published, value in releases:
        group = vintages.setdefault(period, [])
        if group:
            previous, _, old_value = group[-1]
            group[-1] = (previous, (date.fromisoformat(published)-timedelta(days=1)).isoformat(), old_value)
        group.append((published, "9999-12-31", value))
    history = dict(assets=["SYNTH_A", "SYNTH_B"], currency="USD", synthetic=True)
    captured = datetime(2024, 5, 17, tzinfo=timezone.utc)
    result = compare_macro_policies(config, history, pd.DataFrame(prices), vintages, captured,
                                    "SYNTH_MONTHLY_INDEX", cancel, progress)
    result.update(name="Synthetic monthly release study", source=dict(
        kind="synthetic-monthly-example-v1", synthetic=True, captured_utc=captured.isoformat(),
        calendar="Illustrative weekdays, including exchange holidays", rows=prices,
        releases=[dict(period=p, published=d, value=v) for p,d,v in releases]))
    return result
