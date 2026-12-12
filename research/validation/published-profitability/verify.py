"""Independent monthly ranking, subsequent-return and whole-share ledger checks."""
import argparse
import csv
from datetime import date
from decimal import Decimal
from fractions import Fraction
import json
from math import isclose
from pathlib import Path
from statistics import correlation

D=Decimal


def average_ranks(values):
    return [sum(x<v for x in values)+(1+sum(x==v for x in values))/2 for v in values]


def verify(export, filings, prices):
    result=json.loads(export.read_text(encoding='utf-8'))
    source=result['inputs']['history']['source']
    protocol=source['protocol']
    assets=list(result['inputs']['history']['assets'])
    raw=json.loads(filings.read_text(encoding='utf-8'))['facts']
    with prices.open(newline='',encoding='utf-8-sig') as handle:
        panel={r['date']:[D(r[a]) for a in assets] for r in csv.DictReader(handle) if int(r['date'][:4]) in protocol['folds']}
    days=list(panel)
    chronology={d:i for i,d in enumerate(days)}
    details=result['results']['Filing evidence']
    comparisons=0
    monthly={}
    for month in result['results']['Profitability test']['formations']:
        clock=month['formation']
        ratios=[]
        for asset in assets:
            income=raw[asset]['NetIncomeLoss']
            balance=raw[asset]['Assets']
            dated=[r for r in income if r['filed']<clock and r['form'] in ('10-K','10-K/A')
                   and r['start'] and 330<=(date.fromisoformat(r['end'])-date.fromisoformat(r['start'])).days+1<=400]
            last=max((r['end'],r['filed']) for r in dated)
            latest=[r for r in dated if (r['end'],r['filed'])==last]
            assert (date.fromisoformat(clock)-date.fromisoformat(last[0])).days<=550
            pairs={(Fraction(r['val']),Fraction(b['val'])) for r in latest for b in balance
                   if r['accn']==b['accn'] and r['end']==b['end'] and r['filed']==b['filed'] and not b.get('start')}
            assert len(pairs)==1
            num,den=pairs.pop()
            ratio=num/den
            record=next(r for r in details['issuer_ranks'] if r['asset']==asset and r['formation']==clock)
            assert record['period_end']==last[0] and record['filed']==last[1]
            assert record['accessions']==sorted({r['accn'] for r in latest})
            assert isclose(float(ratio),record['score'],rel_tol=0,abs_tol=1e-14)
            ratios.append(ratio)
        ranks=average_ranks(ratios)
        for asset,rank in zip(assets,ranks):
            assert next(r['rank'] for r in details['issuer_ranks'] if r['formation']==clock and r['asset']==asset)==rank
        selected=[i for i,r in enumerate(ranks) if r>=sorted(ranks,reverse=True)[1]]
        assert [assets[k] for k in selected]==month['selected']
        monthly[clock]=selected
        for label in (r for r in details['forward_labels'] if r['formation']==clock):
            i=chronology[clock]
            h=i+1+label['horizon']
            if h>=len(days) or days[h][:4]!=clock[:4]:
                assert label['outcome'] is None and label['rank_ic'] is None
                continue
            assert (label['entry'],label['outcome'])==(days[i+1],days[h])
            forward=[x/y-1 for x,y in zip(panel[days[h]],panel[days[i+1]])]
            ic=correlation(ranks,average_ranks(forward))
            assert isclose(ic,label['rank_ic'],rel_tol=0,abs_tol=1e-12)
            comparisons+=1

    observed=result['results']['Monthly accounts']
    reported={r['date']:r for r in observed['wealth']}
    orders={(r['policy'],r['date'],r['asset']):r for r in observed['trades']}
    verified_orders=0
    worst=D(0)
    for year in protocol['folds']:
        for policy in ('quality','equal'):
            cash=D(100000)
            shares=[0]*len(assets)
            pending=None
            for day in (d for d in days if d[:4]==str(year)):
                marks=panel[day]
                if pending is not None:
                    deltas=[p-s for p,s in zip(pending,shares)]
                    costs=[D(d)*p*(1+D(3 if d>0 else -3)/10000) for d,p in zip(deltas,marks)]
                    fees=sum(abs(c)*D(2)/10000 for c in costs)
                    projected=cash-sum(costs)-fees
                    # The registered long-only run funds all submitted orders at the observed next close.
                    assert projected>=0
                    for asset,quantity in zip(assets,deltas):
                        if quantity:
                            row=orders[policy,day,asset]
                            assert row['quantity']==quantity and row['accepted'] and row['signal_date']==previous
                            verified_orders+=1
                    cash,shares,pending=projected,pending,None
                nav=cash+sum(n*p for n,p in zip(shares,marks))
                worst=max(worst,abs(nav-D(str(reported[day][policy]))))
                if day in monthly:
                    chosen=monthly[day] if policy=='quality' else list(range(len(assets)))
                    pending=[int(nav*D('.9')/len(chosen)/p) if k in chosen else 0 for k,p in enumerate(marks)]
                previous=day
    assert verified_orders==len(observed['trades']) and worst<D('0.000001')
    return dict(issuer_months=len(monthly)*len(assets),rank_correlations=comparisons,
        daily_account_marks=len(days)*2,matched_order_legs=verified_orders,max_nav_difference_usd=float(worst),
        filings_distribution=source['filing_distribution']['kind'],private_prices_in_report=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('export','filings','prices'):
        parser.add_argument('--'+name,required=True,type=Path)
    args=parser.parse_args()
    print(json.dumps(verify(args.export,args.filings,args.prices),indent=2))
