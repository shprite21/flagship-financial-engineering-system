from decimal import Decimal as D

from personal_portfolio.account import history
from personal_portfolio.coverage import apply_coverage
from personal_portfolio.market_history import parse_page, plan_key


def test_demerger_and_isin_change_conserve_basis_and_ignore_future_prices():
    def record(kind,dt,i,**rest):
        return dict(kind=kind,date=dt,instrument=i,account='Test',**rest)
    rows=[record('buy','2024-01-01','A',quantity='10',amount='1000',price='100',funding='bank'),
          record('reorganisation','2024-01-02','A',underlying='B',weight='.1',quantity='1',name='Child'),
          record('reorganisation','2024-01-03','B',underlying='C',weight='1',quantity='2',name='New ISIN')]
    before=history(rows,'2024-01-03')
    assert [(h['instrument'],h['units'],h['basis']) for h in before['2024-01-03']['holdings']]==[('A',D(10),D(900)),('C',D(20),D(100))]
    assert before==history(rows+[record('mark','2024-01-04','A',price='1000000')],'2024-01-03')


def test_gap_masks_account_but_preserves_listed_sleeve():
    def r(k,i,**kw):return dict(kind=k,date='2024-01-02',instrument=i,account='T',**kw)
    rows=[r('opening_cash','',amount='100'),r('buy','S',wrapper='stock',quantity='1',price='20',amount='20'),
          r('mark','S',price='21'),r('sell','F',wrapper='fund',quantity='0.02',price='100',amount='2',funding='bank')]
    timeline=history(rows,'2024-01-02')
    point=apply_coverage(timeline,rows,{'version':1})['series'][0]
    assert point['stock']==21 and point['nav'] is None and point['fund'] is None


def test_legacy_and_current_exchange_formats_and_growth_plan_identity():
    dt='2024-01-02'
    for raw in [b'ISIN,SERIES,TIMESTAMP,CLOSE\nTEST,EQ,02-JAN-2024,10\n',
                b'ISIN,SctySrs,TradDt,ClsPric,FinInstrmTp\nTEST,EQ,2024-01-02,10,STK\n']:
        assert parse_page('NSE',raw,dt,dt,{'TEST'},{})==[(dt,'TEST','mark','10',2)]
    assert parse_page('BSE',b'ISIN_CODE,CLOSE\nTEST,12\n',dt,dt,{'TEST'},{})[0][3]=='12'
    assert plan_key('Sample Fund of Funds Direct Growth')==plan_key('Sample FOF Direct Plan Growth Option')
