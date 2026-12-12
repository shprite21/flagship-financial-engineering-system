"""Monthly ranking of publication-dated annual income / period-end assets."""
from datetime import date
from math import ceil

import numpy as np
from scipy.stats import rankdata

from .equity_account import ACCOUNT_LIMITATIONS, AccountConfig, simulate_account
from .factor_study import association


class ProfitabilityConfig(AccountConfig):
    history_id: str = ''


def formation(asset, clock, vintages, max_age):
    eligible = [row for row in vintages if row['filed'] < clock]
    result = dict(asset=asset, formation=clock, rank=None, score=None)
    if not eligible:
        return dict(result, status='No prior filing')
    end = max(row['end'] for row in eligible)
    filed = max(row['filed'] for row in eligible if row['end']==end)
    latest = [row for row in eligible if row['end']==end and row['filed']==filed]
    result.update(period_end=end, filed=filed, accessions=sorted({row['accession'] for row in latest}))
    if (date.fromisoformat(clock)-date.fromisoformat(end)).days > max_age:
        return dict(result, status='Stale fiscal period')
    pairs = {(r['income'], r['assets']) for r in latest}
    if len(pairs)!=1 or any(v is None or not np.isfinite(v) for v in next(iter(pairs))):
        return dict(result, status='Missing or ambiguous paired facts')
    income, assets = pairs.pop()
    if assets<=0:
        return dict(result, status='Nonpositive reported assets')
    return dict(result, status='Eligible', income_usd=income, assets_usd=assets,score=income/assets)


def profitability_study(config,history,frame,cancel=lambda:False,progress=lambda *_:None):
    source=history['source']
    if source.get('kind')!='SEC annual profitability vintages':
        raise ValueError('Select the frozen SEC filings and prices for the annual profitability study')
    protocol=source['protocol']
    names=history['assets']
    dates=frame.date.astype(str).tolist()
    prices=frame[names].to_numpy(float)
    folds, formations, ranks, labels, groups, trades, wealth = [], [], [], [], [], [], []
    policies=('quality','equal')
    gross=min(.9,config.maximum_gross)
    for fold_number, year in enumerate(protocol['folds'],1):
        sessions=[i for i,day in enumerate(dates) if day[:4]==str(year)]
        if len(sessions)<2:
            raise ValueError(f'Missing price sessions for {year}')
        first,last=sessions[0],sessions[-1]
        mask=np.zeros(len(dates),dtype=bool)
        targets={policy:np.zeros((len(dates),1,len(names))) for policy in policies}
        previous=None
        for i in sessions:
            if cancel():
                raise InterruptedError()
            if i!=first and dates[i][:7]==dates[i-1][:7]:
                continue
            mask[i]=True
            entries=[formation(name,dates[i],source['vintages'][name],protocol['maximum_age_days_from_period_end']) for name in names]
            active=[k for k,row in enumerate(entries) if row['status']=='Eligible']
            scores=np.array([entries[k]['score'] for k in active])
            ties=len(active)-len(set(scores))
            for k,rank in zip(active,rankdata(scores)):
                entries[k]['rank']=float(rank)
            ranks.extend(entries)
            if len(active)>=3:
                boundary=sorted(scores,reverse=True)[ceil(len(scores)/3)-1]
                picked=[k for k in active if entries[k]['score']>=boundary]
                targets['quality'][i,0,picked]=gross/len(picked)
                targets['equal'][i,0,active]=gross/len(active)
            weights=targets['quality'][i,0]
            change=None if previous is None else float(np.abs(weights-previous).sum()/2)
            previous=weights.copy()
            formations.append(dict(formation=dates[i],year=year,eligible=len(active),unavailable=len(names)-len(active),
                                   ties=ties,selection_turnover=change,selected=[n for n,w in zip(names,weights) if w>0]))
            for group in sorted(set(protocol['groups'].values())):
                members=[k for k,name in enumerate(names) if protocol['groups'][name]==group]
                groups.append(dict(formation=dates[i],group=group,eligible=sum(k in active for k in members),
                                   quality_weight=float(weights[members].sum()),
                                   equal_weight=float(targets['equal'][i,0,members].sum())))
            for horizon in protocol['label_horizons']:
                stop=i+1+horizon
                valid=stop<=last and len(active)>=3
                realized=prices[stop,active]/prices[i+1,active]-1 if valid else []
                ic=association(rankdata(scores),rankdata(realized)) if valid else None
                consumer=[j for j,k in enumerate(active) if protocol['groups'][names[k]]=='consumer']
                within=(association(rankdata(scores[consumer]),rankdata(realized[consumer]))
                        if valid and len(consumer)>=2 else None)
                labels.append(dict(formation=dates[i],fold=year,horizon=horizon,entry=dates[i+1] if i+1<=last else None,
                    outcome=dates[stop] if stop<=last else None,rank_ic=ic,consumer_pair_rank_ic=within,
                    status='Crosses fold end' if stop>last else 'Insufficient breadth' if len(active)<3 else
                           'Constant ranks' if ic is None else 'Scored'))
        fold=dict(year=year)
        curves={}
        for policy in policies:
            account=simulate_account(prices,dates,targets[policy],[policy],names,config,first,last,decision_mask=mask,cancel=cancel)
            curves[policy]=account['equity']
            fold[policy+'_net_return']=account['equity'][-1]['equity']/config.initial_cash-1
            fold[policy+'_commission']=account['metrics']['commission']
            fold[policy+'_slippage']=account['metrics']['slippage']
            fold[policy+'_rejections']=account['metrics']['rejected_rebalances']
            trades.extend(dict(policy=policy,year=year,**order) for order in account['trades'])
        for quality,equal in zip(curves['quality'],curves['equal'],strict=True):
            wealth.append(dict(date=quality['date'],year=year,quality=quality['equity'],equal=equal['equity']))
        fold['excess_return']=fold['quality_net_return']-fold['equal_net_return']
        fold_months=[r for r in formations if r['year']==year]
        turnover=[r['selection_turnover'] for r in fold_months if r['selection_turnover'] is not None]
        month_ic=[r['rank_ic'] for r in labels if r['fold']==year and r['horizon']==protocol['primary_horizon'] and r['rank_ic'] is not None]
        fold.update(formations=len(fold_months),eligible_issuer_months=sum(r['eligible'] for r in fold_months),
                    unavailable_issuer_months=sum(r['unavailable'] for r in fold_months),
                    tied_issuers_beyond_first=sum(r['ties'] for r in fold_months),
                    mean_selection_turnover=float(np.mean(turnover)) if turnover else None,
                    scored_primary_labels=len(month_ic),primary_mean_rank_ic=float(np.mean(month_ic)) if month_ic else None)
        folds.append(fold)
        progress(fold_number,len(protocol['folds']))
    horizon_rows=[]
    for h in protocol['label_horizons']:
        matched=[r['rank_ic'] for r in labels if r['horizon']==h and r['rank_ic'] is not None]
        horizon_rows.append(dict(horizon=h,scored=len(matched),mean_rank_ic=float(np.mean(matched)) if matched else None))
    primary=next(row for row in horizon_rows if row['horizon']==protocol['primary_horizon'])
    wins=sum(row['excess_return']>0 for row in folds)
    registered_terms=(config.initial_cash==100_000 and config.commission_bps==2 and config.slippage_bps==3 and config.maximum_gross==1)
    verdict=primary['mean_rank_ic']>0 and wins>=4 if registered_terms and len(folds)==5 and primary['mean_rank_ic'] is not None else None
    return dict(name='Annual profitability from dated SEC filings',currency=history['currency'],synthetic=history['synthetic'],
        results={'Profitability test':dict(metrics=dict(primary_rank_ic=primary['mean_rank_ic'],positive_folds=wins,
            assessed_folds=len(folds),registered_account_terms=registered_terms,met_registered_threshold=verdict),
            annual_accounts=folds,horizon_decay=horizon_rows,formations=formations),
            'Filing evidence':dict(issuer_ranks=ranks,sector_exposure=groups,forward_labels=labels),
            'Monthly accounts':dict(wealth=wealth,trades=trades)},
        charts=[dict(section='Profitability test',table='annual_accounts',x='year',keys=['quality_net_return','equal_net_return'],
                     label='Annual net return per dollar · profitability and equal weight')],
        limitations=ACCOUNT_LIMITATIONS+['Six retrospectively selected equities. Profitability uses year-end assets. Subsequent vendor corrections and missing filings can affect this reconstruction.',
            'Annual accounts start in cash. The consumer pair is the only within-group comparison. Recorded ranks and adjusted-price fills cannot establish a market-wide effect.'])
