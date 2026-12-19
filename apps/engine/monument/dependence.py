"""Realized risk, pair-weighted correlation and the theoretical equal-stock curve."""
from math import fsum, sqrt
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from data.index_chain import Identifier, Record


class Simulation(Record):
    names: int = Field(ge=1, le=200)
    volatility_pct: int = Field(ge=0, le=100)
    rho_bp: int | None = Field(ge=-10000, le=10000)

    @model_validator(mode="after")
    def valid_correlation(self):
        # None means the exact singular lower bound, including non-terminating decimals.
        if self.names == 1 and self.rho_bp is not None:
            raise ValueError("One stock has no pair correlation")
        if self.rho_bp is not None and self.rho_bp*(self.names-1) < -10000:
            raise ValueError("Non-PSD common correlation")
        return self


class Curve(Record):
    lower: float | None
    rho: float | None
    sigma: float
    sensitivity: tuple[tuple[float,float], ...]


def simulate(settings: Simulation):
    n = settings.names
    sigma = settings.volatility_pct/100
    if n == 1:
        return Curve(lower=None, rho=None, sigma=sigma, sensitivity=())
    lower = -1/(n-1)
    rho = lower if settings.rho_bp is None else settings.rho_bp/10000
    # Parametrize the curve by fraction of distance from the PSD boundary.
    line = tuple((lower+(1-lower)*j/100, sigma*sqrt(j/100)) for j in range(101))
    multiplier = 0. if settings.rho_bp is None else (10000+settings.rho_bp*(n-1))/(10000*n)
    return Curve(lower=lower, rho=rho, sigma=sigma*sqrt(multiplier), sensitivity=line)


class Matrix(Record):
    covariance: tuple[tuple[float, ...], ...]
    correlation: tuple[tuple[float, ...], ...]


class SectorRisk(Record):
    name: Identifier
    return_dispersion: float
    volatility_dispersion: float


class Risk(Record):
    missing: tuple[Identifier, ...]
    coverage: float
    reason: Literal["incomplete", "zero_variance", "non_psd", "small_denominator"] | None = None
    rank: int | None = None
    min_eigenvalue: float | None = None
    direct_sample_variance: float | None = None
    variance: float | None = None
    diagonal: float | None = None
    cross: float | None = None
    average: float | None = None
    stock_sigma: tuple[float, ...] = ()
    return_dispersion: float | None = None
    volatility_dispersion: float | None = None
    sectors: tuple[SectorRisk, ...] = ()


def pair_sum(exposure, correlation=None):
    """Sum both off-diagonal triangles, excluding self pairs."""
    i,j = np.triu_indices(len(exposure),1)
    terms = 2*exposure[i]*exposure[j]
    if correlation is not None:
        terms *= correlation[i,j]
    return fsum(terms)


def dispersion(weights, values):
    return sqrt(fsum(weights*(values-fsum(weights*values))**2))


def spectrum(matrix):
    if (matrix.ndim!=2 or matrix.shape[0]!=matrix.shape[1] or not np.isfinite(matrix).all()
            or not np.allclose(matrix,matrix.T,rtol=0,atol=1e-13)):
        raise ValueError("Nonfinite or asymmetric matrix")
    eigenvalues = np.linalg.eigvalsh(matrix)
    # Store the diagnostic to twelve decimals. Test the raw value before rounding.
    return round(float(eigenvalues[0]),12), int(sum(eigenvalues>1e-10)), eigenvalues[0]>=-1e-10


def realized(assets, prices, shrink: bool):
    weights = np.array([a.weight for a in assets])
    if (len(assets)<2 or prices.shape!=(21,len(assets)) or abs(fsum(weights)-1)>1e-12
            or len({a.symbol for a in assets})!=len(assets) or np.any(prices<=0) or np.isinf(prices).any()):
        raise ValueError("Invalid synchronized panel")
    absent = np.isnan(prices).any(axis=0)
    if absent.any():
        return Risk(reason="incomplete", missing=tuple(a.symbol for a,m in zip(assets,absent) if m),
                    coverage=fsum(weights[~absent])), None
    returns = prices[1:]/prices[:-1]-1
    portfolio = np.sum(returns*weights,axis=1)
    direct = float(np.var(portfolio,ddof=1))
    centered = returns-returns.mean(axis=0)
    sample = centered.T@centered/19
    if np.any(np.diag(sample)<=1e-16):
        return Risk(reason="zero_variance",missing=(),coverage=1.,direct_sample_variance=direct), None
    covariance = .75*sample+.25*np.diag(np.diag(sample)) if shrink else sample
    sigma = np.sqrt(np.diag(covariance))
    correlation = covariance/np.outer(sigma,sigma)
    minimum, rank, psd = spectrum(correlation)
    fields = dict(missing=(),coverage=1.,min_eigenvalue=minimum,rank=rank,direct_sample_variance=direct)
    if not psd:
        return Risk(**fields,reason="non_psd"),None
    exposure = weights*sigma
    denominator = pair_sum(exposure)
    if denominator <= 1e-16:
        return Risk(**fields,reason="small_denominator"),None
    diagonal = fsum(exposure**2)
    cross = pair_sum(exposure,correlation)
    variance = fsum((covariance*np.outer(weights,weights)).flat)
    expected = .75*direct+.25*diagonal if shrink else direct
    if variance < -1e-16 or max(abs(diagonal+cross-variance),abs(expected-variance))>1e-14:
        raise ValueError("Risk identity mismatch")
    if variance<0:
        variance=expected  # Roundoff at perfect cancellation. Use the direct return calculation.
    changes = prices[-1]/prices[0]-1
    sectors = []
    for name in sorted({a.sector for a in assets}):
        group = np.array([a.sector==name for a in assets])
        local = weights[group]/fsum(weights[group])
        sectors.append(SectorRisk(name=name,return_dispersion=dispersion(local,changes[group]),
                                  volatility_dispersion=dispersion(local,sigma[group])))
    report = Risk(**fields,variance=variance,diagonal=diagonal,cross=cross,average=cross/denominator,
                  stock_sigma=tuple(sigma),return_dispersion=dispersion(weights,changes),
                  volatility_dispersion=dispersion(weights,sigma),sectors=tuple(sectors))
    return report, Matrix(covariance=tuple(map(tuple,covariance)),correlation=tuple(map(tuple,correlation)))
