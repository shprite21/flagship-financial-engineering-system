import numpy as np
import pandas as pd
import pytest

from qresearch.equity_account import AccountConfig, performance, simulate_account
from qresearch.published_profitability import ProfitabilityConfig, formation, profitability_study


def filing(end, published, income, assets, accession):
    return dict(end=end,filed=published,income=income,assets=assets,accession=accession)


def test_formation_respects_release_day_revisions_and_missing_facts():
    rows=[filing('2019-12-31','2020-02-03',20,100,'original'),
          filing('2019-12-31','2020-03-02',30,100,'amendment'),
          filing('2018-12-31','2020-03-03',80,100,'older')]
    assert formation('A','2020-02-03',rows,550)['status']=='No prior filing'
    assert formation('A','2020-03-02',rows,550)['score']==.2
    assert formation('A','2020-03-04',rows,550)['score']==.3
    assert formation('A','2022-03-04',rows,550)['status']=='Stale fiscal period'
    conflict=rows+[filing('2019-12-31','2020-03-02',40,100,'other')]
    assert formation('A','2020-03-04',conflict,550)['score'] is None
    assert formation('A','2020-03-04',[dict(rows[0],income=None)],550)['score'] is None
    assert formation('A','2020-03-04',[dict(rows[0],assets=0)],550)['score'] is None


def test_scheduled_orders_hold_units_between_decisions_and_liquidate_when_requested():
    prices=np.array([[10],[10],[20],[50],[40]],float)
    targets=np.full((5,1,1),.5)
    schedule=np.array([True,False,False,True,False])
    config=AccountConfig(initial_cash=100,commission_bps=0,slippage_bps=0)
    def account(**kwargs):
        return simulate_account(prices,list('abcde'),targets,['quality'],['A'],config,**kwargs)
    held=account(decision_mask=schedule)
    assert [r['positions']['A'] for r in held['equity']]==[0,5,5,5,3]
    assert [r['equity'] for r in held['equity']]==[100,100,150,300,250]
    assert [r['date'] for r in held['trades']]==['b','e']
    liquidated=account(decision_mask=[True,False,False,False,False],liquidate=True)
    assert liquidated['equity'][-1]['positions']['A']==0
    assert account(decision_mask=[True]*5)==account()
    with pytest.raises(ValueError,match='boolean'):
        account(decision_mask=[1]*5)


def test_scheduled_account_rejects_unpriceable_targets_and_invalid_windows():
    dates=['2021-01-04','2021-01-05']
    config=AccountConfig(initial_cash=100_000)
    def run(prices, weight, **kwargs):
        return simulate_account(np.array(prices).reshape(-1,1),dates,np.full((2,1,1),weight),
                                ['quality'],['A'],config,decision_mask=[True,False],**kwargs)
    with pytest.raises(ValueError,match='evaluation interval'):
        run([10,10],.9,start=1)
    with pytest.raises(ValueError,match='gross exposure'):
        run([10,10],1.1)
    with pytest.raises(ValueError,match='Whole-share sizing'):
        run([1e-10,1e-10],.9)
    with pytest.raises(ValueError,match='finite account observations'):
        performance([100,np.nan])


def test_profitability_requires_its_frozen_source_and_sessions_and_honors_cancellation():
    dates=['2021-01-04','2021-01-05']
    frame=pd.DataFrame({'date':dates,'A':[10,10]})
    source={'kind':'SEC annual profitability vintages','protocol':{'folds':[2021]}}
    def run(data, cancel=lambda:False):
        history=dict(assets=['A'],currency='USD',synthetic=True,source=data)
        return profitability_study(ProfitabilityConfig(),history,frame,cancel=cancel)
    with pytest.raises(ValueError,match='frozen SEC filings'):
        run({'kind':'Unrelated dataset'})
    with pytest.raises(ValueError,match='Missing price sessions for 2022'):
        run(dict(source,protocol={'folds':[2022]}))
    with pytest.raises(InterruptedError):
        run(source,cancel=lambda:True)


def test_hand_ranked_universe_forward_labels_and_fold_boundary():
    names=list('ABCDEF')
    dates=pd.bdate_range('2021-01-01','2022-02-07').strftime('%Y-%m-%d').tolist()
    # Returns have the same order as profitability, except for the A/B tie. F lacks a filing.
    frame=pd.DataFrame({name:10*np.exp(np.arange(len(dates))*r) for name,r in zip(names,[.003,.002,.001,0.,-.001,-.002])})
    frame['date']=dates
    values=dict(A=4,B=4,C=3,D=2,E=1)
    source=dict(kind='SEC annual profitability vintages',protocol=dict(folds=[2021,2022],groups={n:'consumer' if n in 'AB' else n for n in names},
        maximum_age_days_from_period_end=550,label_horizons=[1,5,21],primary_horizon=21),
        vintages={n:[filing('2020-01-01','2020-03-01',values[n],100,'x')] if n in values else [] for n in names})
    res=profitability_study(ProfitabilityConfig(),dict(source=source,assets=names,currency='USD',synthetic=True),frame)['results']
    first=res['Profitability test']['formations'][0]
    assert (first['eligible'],first['ties'],first['selected'])==(5,1,['A','B'])
    ranks=res['Filing evidence']['issuer_ranks'][:6]
    assert [r['rank'] for r in ranks]==[4.5,4.5,3,2,1,None]
    first_ic=res['Filing evidence']['forward_labels'][0]
    assert first_ic['rank_ic']==pytest.approx(np.corrcoef([4.5,4.5,3,2,1],[5,4,3,2,1])[0,1],abs=1e-12)
    assert first_ic['consumer_pair_rank_ic'] is None
    assert first_ic['entry']==dates[1] and first_ic['outcome']==dates[2]
    assert all(r['outcome'] is None or r['outcome'][:4]==str(r['fold']) for r in res['Filing evidence']['forward_labels'])
    assert res['Profitability test']['annual_accounts'][1]['quality_net_return']==0
