"""Static replication of a European protective put, per underlying share."""
from math import exp, ulp

from .options import EuropeanTerms, values


def replication(c: EuropeanTerms, cancel=lambda: False, progress=lambda *_: None):
    bond = c.strike * exp(-c.rate * c.maturity_years)
    terms = (c.strike, c.maturity_years, c.rate, c.volatility)

    def legs(spot):
        call = values(spot, *terms, 'call')['price']
        put = values(spot, *terms, 'put')['price']
        return dict(spot=spot, call=call, put=put, forward_value=spot-bond,
                    call_bond=call+bond, put_share=put+spot)

    curve = []
    for i in range(101):
        if cancel():
            raise InterruptedError()
        curve.append(legs(c.spot * (50+i) / 100))
    progress(1, 2)
    # At expiry these legs follow from the contract, independently of the pricer.
    payoffs = []
    for spot in sorted({0., c.strike/2, c.strike, 1.5*c.strike, 2*c.strike, c.spot}):
        call, put = max(spot-c.strike, 0.), max(c.strike-spot, 0.)
        payoffs.append(dict(spot=spot, call=call, put=put, call_bond=call+c.strike, put_share=put+spot))

    center = legs(c.spot)
    residual = center['call_bond']-center['put_share']
    tolerance = 32 * ulp(max(center['call_bond'], center['put_share'], c.spot, bond))
    kink = (not c.maturity_years or not c.volatility) and c.spot == bond
    cd = values(c.spot, *terms, 'call')['delta']
    pd = values(c.spot, *terms, 'put')['delta']
    bump = c.spot * 1e-5
    upper, lower = c.spot+bump, c.spot-bump
    fd = None if kink else (legs(upper)['call']-legs(lower)['call']) / (upper-lower)
    metrics = dict(**center, discounted_strike=bond, residual=residual, tolerance=tolerance,
                   parity_pass=abs(residual)<=tolerance, call_delta=None if kink else cd,
                   put_delta=None if kink else pd, delta_residual=None if kink else cd-pd-1.,
                   fd_call_delta=fd, fd_bump=bump, fd_error=None if kink else fd-cd)
    progress(2, 2)
    return dict(name='European put–call parity', synthetic=True,
                results={'Replication': dict(metrics=metrics, curve=curve, payoffs=payoffs)},
                charts=[dict(section='Replication', table='curve', x='spot', keys=['call','put','forward_value'],
                             label='Premium and forward value per share')],
                limitations=['Model scenario with European exercise, zero dividends and frictionless funding. Prices are theoretical currency units per share.',
                             'A centered spot difference approximates call delta. The bump may cross a kink. At the kink ordinary leg deltas are undefined.',
                             'The comparison tolerance is 32 binary64 spacings at portfolio scale. Parity alone cannot validate each premium.'])
