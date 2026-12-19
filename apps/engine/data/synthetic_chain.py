"""Deterministic offline chain provider. Dates, listings, quotes and clocks are fictional."""
from datetime import datetime, timedelta, timezone
from math import exp

from data.index_chain import Capture, Cycle, Instrument, Quote, Reference, Scenario
from evidence.storage import digest
from qresearch.index_options import european

START = datetime(2026, 12, 14, 5, 0, tzinfo=timezone.utc)
EXPIRIES = {
    "weekly": datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc),
    "monthly": datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc),
}
STEPS = ("fresh", "stale", "partial", "crossed", "recovered")


class SyntheticChain:
    def snapshot(self, cycle: Cycle, scenario: Scenario) -> Capture:
        step = STEPS.index(scenario)
        cutoff = START + timedelta(seconds=step * 5)
        expiry = EXPIRIES[cycle]
        tau = (expiry - cutoff).total_seconds() / (365 * 86400)
        rate, dividend = .06, .012
        spot = 25012.5 + step * 2
        forward = spot * exp((rate - dividend) * tau)
        tick = .05
        master = digest(dict(provider="synthetic-v1", expiry=expiry, tick=tick, lot=50,
                             strikes=list(range(24500, 25501, 50))))

        def observation(seq, stale=False):
            event = cutoff - timedelta(milliseconds=5100 if stale else 120 + 7 * seq)
            return dict(event=event, received=event + timedelta(milliseconds=40),
                        sequence=step * 100 + seq)

        contracts, quotes = [], []
        for i in range(-10, 11):
            strike = 25000 + i * 50
            vol = .147 + .00024 * i**2 - .0011 * i + (.01 if cycle == "monthly" else 0)
            for side in ("CE", "PE"):
                symbol = f"SIM:NIFTY-{expiry:%Y%m%d}-{strike}-{side}"
                contract = Instrument(
                    contract=symbol[4:], symbol=symbol, parent="NIFTY50", segment="NSE-FO",
                    currency="INR", style="European", settlement="cash", side=side,
                    strike=float(strike), lot=50, multiplier=1, tick=tick, expiry=expiry,
                    last_trade=expiry, valid_from=START - timedelta(days=20), valid_until=expiry,
                    known_from=START - timedelta(days=21), source_sha256=master,
                )
                contracts.append(contract)
                fault = i == 0 and side == "CE"
                if fault and scenario == "partial":
                    continue
                seq = 3 + len(contracts)
                stamp = observation(seq, fault and scenario == "stale")
                theory = european(forward, strike, tau, rate, vol, side, forward=True)
                mid_ticks = round(theory.price / tick)
                width = 3 + abs(i)
                bid = round((mid_ticks - width) * tick, 2)
                ask = round((mid_ticks + width) * tick, 2)
                if fault and scenario == "crossed":
                    ask = round(bid - tick, 2)
                activity = 12 - abs(i - (3 if side == "CE" else -2))
                prior = 5000 + 5200 * max(0, activity) + (seq * 1879) % 8500
                shares = 50 * (2 + (seq * 31) % 19)
                quotes.append(Quote(
                    **stamp, symbol=symbol, instrument_version=contract.version(),
                    bid=bid, ask=ask, bid_size=shares, ask_size=shares + 50,
                    last=round((mid_ticks + seq % 3 - 1) * tick, 2),
                    traded=stamp["event"] - timedelta(milliseconds=25),
                    volume=(11 - abs(i)) * 2340 + (seq * 103) % 5000 + step * 100,
                    oi=prior + (seq * 913) % 4001 - 1800, prior_oi=prior,
                ))
        return Capture(
            schema_version=1, provider="synthetic-v1", rights="synthetic-local-export",
            underlying="NIFTY50", scenario=scenario, cycle=cycle, session="2026-12-14",
            cutoff=cutoff, expiry=expiry, contracts=tuple(contracts), quotes=tuple(quotes),
            rate=rate, dividend=dividend,
            spot=Reference(**observation(1), symbol="SIM:NIFTY50", value=spot),
            vix=Reference(**observation(2), symbol="SIM:INDIAVIX", value=13.75 + .05 * step),
            future=Reference(**observation(3), symbol="SIM:NIFTY-FUT", value=spot + 54.25),
            future_expiry=EXPIRIES["monthly"],
        )
