import csv
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D

import pytest
from lxml import etree as E
from personal_portfolio import imports
from personal_portfolio.account import history,reconciliation
from personal_portfolio.service import read_inputs,analyze,save_report,reproduce
from personal_portfolio.store import Ledger


def csv_bytes(rows):
    out=io.StringIO()
    writer=csv.DictWriter(out,fieldnames=sorted(set().union(*(r.keys() for r in rows))))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()

def stage(ledger,rows,**options):
    return ledger.preview(ledger.file(csv_bytes(rows)),options=options)

def event(kind,day=1,**kwargs):
    return dict(kind=kind,date=f'2026-04-{day:02}',**kwargs)

def test_fifo_partial_sales_distinct_fills_correspondence_and_restart(tmp_path):
    book=Ledger(tmp_path)
    records=[event('deposit',amount=1000),event('buy',instrument='ETF',fill_id='f1',order_id='o1',quantity=2,price=50),
             event('buy',instrument='ETF',fill_id='f2',order_id='o1',quantity=2,price=50),
             event('buy',2,instrument='ETF',fill_id='f3',quantity=2,price=80),
             event('sell',3,instrument='ETF',fill_id='f4',quantity=3,price=90,fees=2,settlement='2026-04-06'),
             event('mark',3,instrument='ETF',price=100)]
    first=stage(book,records)
    assert not book.records()
    with ThreadPoolExecutor(max_workers=3) as pool:
        receipts=list(pool.map(book.confirm,[first['id']]*3))
    assert all(r['counts']['accepted']==6 for r in receipts)
    corroboration=[dict(records[1],name='Fund label'),dict(records[2],name='Fund label')]
    assert book.confirm(stage(book,corroboration)['id'])['counts']['matched']==2
    s=history(Ledger(tmp_path).records(),'2026-04-06')
    assert s['2026-04-03']['cash']==640
    assert s['2026-04-03']['unsettled']==268
    assert s['2026-04-06']['cash']==908
    assert s['2026-04-06']['realised']==120
    pos=s['2026-04-06']['holdings'][0]
    assert pos['basis']==210 and pos['average_cost']==60 and pos['pnl']==90
    assert s['2026-04-06']['pnl']==208

def test_order_summary_replaced_only_by_full_matching_set(tmp_path):
    book=Ledger(tmp_path)
    src=book.file(b'Stock name,ISIN,Exchange Order Id,Order status,Type,Quantity,Value,Execution date and time\nA,SYN,A5,Executed,BUY,3,100,01-04-2026 10:00 AM')
    result=book.confirm(book.preview(src)['id'])
    assert result['rows'][0]['record']['timestamp_utc'].endswith('04:30:00+00:00')
    assert result['rows'][0]['record']['net_amount']=='-100'
    fill=event('buy',instrument='SYN',order_id='other-id',reference='A5',fill_id='F1',quantity=1,price=40,fees=1)
    book.confirm(stage(book,[fill])['id'])
    s=history(book.records(),'2026-04-01')['2026-04-01']
    assert s['cash']==-100 and s['holdings'][0]['units']==3 and s['issues']
    book.confirm(stage(book,[dict(fill,fill_id='F2',quantity=2,price=30)])['id'])
    s=history(book.records(),'2026-04-01')['2026-04-01']
    assert s['cash']==-102 and s['holdings'][0]['units']==3 and not s['issues']

def test_external_boundary_transfer_split_dividend_basis(tmp_path):
    book=Ledger(tmp_path)
    records=[event('buy',instrument='F',wrapper='fund',quantity='2.5',price=40,funding='bank'),
             event('dividend',2,instrument='F',amount=5,funding='bank'),event('mark',instrument='F',price=40),
             event('split',3,instrument='F',quantity=2),event('mark',3,instrument='F',price=20),
             event('transfer_out',4,instrument='F',quantity=1,counterparty='Other'),
             event('bonus',5,instrument='F',quantity=1),event('mark',5,instrument='F',price=16),
             event('opening',6,instrument='Unknown',quantity=3),event('sell',7,instrument='Unknown',quantity=1,price=15)]
    book.confirm(stage(book,records)['id'])
    h=history(book.records(),'2026-04-07')
    assert h['2026-04-01']['contributions']==100
    assert h['2026-04-02']['contributions']==95 and h['2026-04-02']['income']==5 and h['2026-04-02']['cash']==0
    assert h['2026-04-03']['nav']==100 and h['2026-04-03']['pnl']==5
    assert sorted((r['units'],r['basis']) for r in h['2026-04-04']['holdings'])==[(1,20),(4,80)]
    assert h['2026-04-07']['realised'] is None and h['2026-04-07']['pnl'] is None

def test_corrections_effective_date_receipt_and_disagreement(tmp_path):
    book=Ledger(tmp_path)
    receipt=book.confirm(stage(book,[event('deposit',amount=1000,reference='D1')])['id'])
    target=receipt['rows'][0]['event']
    book.confirm(stage(book,[event('reversal',2,reference=target),event('deposit',2,amount=900,reference='D1'),
                             event('cash_snapshot',2,amount=901)])['id'])
    rec=book.records()
    h=history(rec,'2026-04-02')
    assert h['2026-04-01']['cash']==1000 and h['2026-04-02']['cash']==900
    mismatch=reconciliation(rec,h)[0]
    assert mismatch['difference']==-1 and mismatch['status']=='difference'

def test_ambiguous_sources_and_conflicting_ids_require_review(tmp_path):
    book=Ledger(tmp_path)
    raw=event('buy',instrument='X',price=50,quantity=1)
    book.confirm(stage(book,[raw])['id'])
    assert stage(book,[dict(raw,name='Other source')])['counts']['deferred']==1
    r=stage(book,[dict(raw,price=40,fill_id='one'),dict(raw,price=35,fill_id='one')])
    assert r['counts']['deferred']==1 and book.confirm(r['id'])['counts']['deferred']==1
    assert book.records()[0]['amount']=='50'

def test_limits_and_selected_workbook(tmp_path,monkeypatch):
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    root=E.Element('workbook',nsmap={None:ns,'r':rel})
    sheets=E.SubElement(root,'sheets')
    for i,name in enumerate(('Cover','Details'),1):
        E.SubElement(sheets,'sheet',name=name,attrib={'{'+rel+'}id':str(i)})
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as z:
        z.writestr('xl/workbook.xml',E.tostring(root))
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships><Relationship Id="1" Target="worksheets/sheet1.xml"/><Relationship Id="2" Target="worksheets/sheet2.xml"/></Relationships>')
        for i,rows in enumerate(([['Cover']],[['Local transcription'],['Action','Business day','INR'],['deposit','2026-04-01','400'],['deposit','bad date','300']]),1):
            sheet=E.Element('worksheet',nsmap={None:ns})
            content=E.SubElement(sheet,'sheetData')
            for idx,cells in enumerate(rows,1):
                row=E.SubElement(content,'row',r=str(idx))
                for j,text in enumerate(cells):
                    cell=E.SubElement(row,'c',t='inlineStr',r=chr(65+j)+str(idx))
                    E.SubElement(E.SubElement(cell,'is'),'t').text=text
            z.writestr(f'xl/worksheets/sheet{i}.xml',E.tostring(sheet))
    raw=output.getvalue()
    book=Ledger(tmp_path)
    r=book.preview(book.file(raw),'Details',2,'transcribed',{'kind':'Action','date':'Business day','amount':'INR'})
    assert r['counts']=={'accepted':1,'matched':0,'rejected':1,'deferred':0}
    assert r['rows'][1]['num']==4
    assert book.bytes(book.file(raw))==raw
    monkeypatch.setattr(imports,'MAX_EXPANDED',150)
    with pytest.raises(ValueError,match='expansion'): imports.inspect(raw)

def test_frozen_report_replay_after_edit(tmp_path):
    book=Ledger(tmp_path)
    rows=[event('deposit',amount=10000),event('buy',instrument='SYN',quantity=40,price=100,fees=10),
          event('mark',instrument='SYN',price=100),event('deposit',2,amount=5000),event('mark',2,instrument='SYN',price=100)]
    for i in (1,2):rows.append(event('benchmark',i,instrument='NIFTY 50 TRI',price=100,convention='TRI'))
    book.confirm(stage(book,rows)['id'])
    snap=save_report(book,{})
    with book.db() as c: manifest=json.loads(c.execute('select manifest from reports where id=?',(snap['id'],)).fetchone()[0])
    book.confirm(stage(book,[event('fee',2,amount=100)])['id'])
    replay=reproduce(manifest)
    assert replay['overview']['cash']==10990 and replay['overview']['nav']==14990
    assert replay['performance']['metrics']['twr']==pytest.approx(-.001)
    assert replay['performance']['series'][-1]['benchmark_wealth']==15000
    assert analyze(read_inputs(book),{})['overview']['nav']==14890

def test_supported_benchmark_blend_and_native_nifty_import(tmp_path):
    from personal_portfolio.performance import policy_levels
    b=Ledger(tmp_path)
    src=b.file(b'IndexName,Date,Total Returns Index,Net Total Return Index\nNifty 50,01-Apr-2026,100,98\nNifty 50,02-Apr-2026,110,100')
    b.confirm(b.preview(src)['id'])
    b.confirm(stage(b,[event('benchmark',instrument='Debt',price=200,convention='TRI'),event('benchmark',2,instrument='Debt',price=200,convention='TRI')])['id'])
    blend=policy_levels(b.records(),{'NIFTY 50 TRI':.6,'Debt':.4})
    assert len(blend)==2 and float(blend[-1]['price'])==pytest.approx(106)

def test_transfers_are_matched_across_covered_accounts(tmp_path):
    b=Ledger(tmp_path)
    movements=[event('deposit',amount=500),event('transfer_out',2,amount=150,counterparty='Demat',reference='internal')]
    b.confirm(stage(b,movements)['id'])
    matched=b.confirm(stage(b,[event('transfer_in',2,account='Demat',amount=150,counterparty='Groww',reference='internal')])['id'])
    assert matched['counts']['matched']==1
    s=history(b.records(),'2026-04-02')['2026-04-02']
    assert s['cash_by_account']=={'Groww':350,'Demat':150} and s['contributions']==500

def test_frozen_attribution_begins_after_definition_and_assignment():
    from personal_portfolio.service import strategy_attribution
    rows=[event('deposit',amount=300),event('buy',quantity=2,price=100,instrument='A'),event('mark',instrument='A',price=100),
          event('strategy_definition',tag='Hold',reference='version-1',definition='Hold two units',recorded='2026-04-02T08:00:00Z'),
          event('tag',instrument='A',tag='Hold',reference='version-1',frozen='2026-04-01',recorded='2026-04-02T10:00:00Z'),
          event('mark',2,instrument='A',price=105),event('mark',3,instrument='A',price=110)]
    rows=[dict(r,account='Groww',id=str(i)) for i,r in enumerate(rows)]
    result=strategy_attribution(history(rows,'2026-04-03'),rows)['rows']
    assigned=[r for r in result if 'frozen actual' in r['tag']]
    assert len(assigned)==1 and assigned[0]['date']=='2026-04-03'
    assert assigned[0]['capital']==210 and assigned[0]['return']==pytest.approx(10/210)

def test_later_corporate_action_and_delayed_nav_cannot_change_previous_inputs():
    from personal_portfolio.service import research_inputs
    records=[event('deposit',amount=100),event('buy',instrument='F',wrapper='fund',price=100,quantity=1),
             event('mark',instrument='F',wrapper='fund',price=100,published='2026-04-01T15:00:00+05:30'),
             event('mark',2,instrument='F',wrapper='fund',price=101,published='2026-04-02T21:00:00+05:30')]
    records=[dict(r,account='Groww',id=str(i)) for i,r in enumerate(records)]
    later=records+[dict(event('split',3,instrument='F',quantity=2),account='Groww',id='later')]
    first,weights=research_inputs(records,history(records,'2026-04-02'))
    changed,_=research_inputs(later,history(later,'2026-04-03'))
    assert first==changed and set(weights)=={'2026-04-01'} and set(first)=={'2026-04-01'}

def test_statement_only_cannot_establish_account_nav(tmp_path):
    b=Ledger(tmp_path)
    b.confirm(stage(b,[event('holding',instrument='A',quantity=2,amount=500)])['id'])
    r=analyze(read_inputs(b),{})
    assert r['overview']['nav'] is None and r['performance']['metrics']['xirr'] is None
    assert list(r['observed_holdings']['2026-04-01'].values())==[500]

def test_equity_sleeve_uses_its_own_investments_and_fees(tmp_path):
    b=Ledger(tmp_path)
    rows=[event('deposit',amount=1000),event('buy',instrument='STOCK',wrapper='stock',quantity=2,price=100,fees=2),
          event('buy',instrument='GOLD',wrapper='etf',quantity=1,price=300),event('mark',instrument='GOLD',price=300),
          event('mark',instrument='STOCK',price=100),event('mark',2,instrument='STOCK',price=110),
          event('benchmark',instrument='NIFTY 50 TRI',convention='TRI',price=100),event('benchmark',2,instrument='NIFTY 50 TRI',convention='TRI',price=100)]
    b.confirm(stage(b,rows)['id'])
    result=analyze(read_inputs(b),{})['equity_performance']
    assert result['metrics']['net_contributions']==202
    assert result['series'][-1]['portfolio_wealth']==220
    assert result['series'][-1]['benchmark_wealth']==202
    assert result['metrics']['twr']==pytest.approx(220/202-1)

@pytest.mark.parametrize('detailed_first',[True,False])
def test_matching_fills_enrich_cash_without_import_order_dependence(tmp_path,detailed_first):
    b=Ledger(tmp_path)
    bare=event('buy',instrument='X',quantity=3,price=20,fill_id='SYN')
    detail=dict(bare,fees=2,settlement='2026-04-02')
    first,next_=(detail,bare) if detailed_first else (bare,detail)
    b.confirm(stage(b,[first])['id'])
    receipt=stage(b,[next_])
    if not detailed_first:
        assert 'fees' not in b.records()[0]
    assert b.confirm(receipt['id'])['counts']['matched']==1
    r=b.records()[0]
    assert r['net_amount']=='-62' and len(r['sources'])==2
    assert history(b.records(),'2026-04-02')['2026-04-02']['cash']==-62
    conflict=stage(b,[dict(detail,fees=5)])
    assert conflict['counts']['deferred']==1
