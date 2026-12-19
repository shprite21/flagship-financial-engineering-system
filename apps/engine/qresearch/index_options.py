"""European index options. Per point, ACT/365F, annual decimal rates, constant curves."""
from math import exp, isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict

from qresearch.options import values


class Sensitivities(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    price: float
    delta: float
    gamma: float | None
    theta_day: float | None
    vega_pct: float | None
    rho_pct: float | None


class Inversion(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    status: Literal["ok", "expired", "bounds", "low_vega", "unbracketed", "nonconverged"]
    iv: float | None = None
    residual: float | None = None
    iterations: int = 0
    model: Sensitivities | None = None


def european(level, strike, years, rate, vol, side, *, dividend=0., forward=False):
    """Spot BSM via prepaid spot. For Black-76 hold F fixed under time/rate bumps."""
    if (side not in ("CE", "PE") or not all(map(isfinite, (level, strike, years, rate, vol, dividend)))
            or abs(dividend) > 1 or abs(rate) > 1 or not 0 <= years <= 10
            or (forward and dividend != 0)):
        raise ValueError("Invalid index pricing terms")
    carry = rate if forward else dividend
    factor = exp(-carry * years)
    prepaid = level * factor
    raw = values(prepaid, strike, years, rate, vol, "call" if side == "CE" else "put")
    theta = raw["theta"]
    rho = -years * raw["price"] if forward else raw["rho"]
    return Sensitivities(
        price=raw["price"], delta=factor * raw["delta"],
        gamma=None if raw["gamma"] is None else factor**2 * raw["gamma"],
        theta_day=None if theta is None else (theta + carry * prepaid * raw["delta"]) / 365,
        vega_pct=None if raw["vega"] is None else raw["vega"] / 100,
        rho_pct=None if rho is None else rho / 100,
    )


def invert(premium, spot, strike, years, rate, dividend, side):
    """Bracketed implied volatility on [0, 5]. Do not turn a poor fit into a mark."""
    if not isfinite(premium):
        raise ValueError("Nonfinite premium")

    def price(vol):
        return european(spot, strike, years, rate, vol, side, dividend=dividend)

    lower = price(0).price
    upper = spot * exp(-dividend * years) if side == "CE" else strike * exp(-rate * years)
    if years == 0:
        return Inversion(status="expired")
    if premium < lower or premium >= upper:
        return Inversion(status="bounds")
    if premium == lower:
        return Inversion(status="low_vega", residual=0.)
    lo, hi = 0., 5.
    if price(hi).price < premium:
        return Inversion(status="unbracketed")
    for iteration in range(1, 81):
        vol = (lo + hi) / 2
        model = price(vol)
        error = model.price - premium
        if abs(error) <= 1e-9 and hi - lo <= 1e-10:
            if model.vega_pct is None or model.vega_pct < 1e-6:
                return Inversion(status="low_vega", residual=error, iterations=iteration)
            return Inversion(status="ok", iv=vol, residual=error, iterations=iteration, model=model)
        if error > 0:
            hi = vol
        else:
            lo = vol
    return Inversion(status="nonconverged", residual=error, iterations=iteration)
