"""Reconcile the staged native Groww reports; original worksheets remain immutable."""
import json
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from .imports import day, inspect, norm, number, table
from .store import digest, encoded, now

ZERO=Decimal(0)
CENT=Decimal('.01')
ACTIONS=(
    dict(kind='reorganisation',date='2024-07-19',instrument='INE205B01023',underlying='INE205B01031',
         quantity='2',weight='1',name='Elecon Engineering',reference='https://nsearchives.nseindia.com/content/circulars/CML62841.pdf'),
    dict(kind='reorganisation',date='2023-07-20',instrument='INE002A01018',underlying='INE758E01017',
         quantity='1',weight='.0468',name='Jio Financial Services',reference='https://www.ril.com/sites/default/files/2023-08/SEIntimation_ApportionmentofCost_0.pdf'),
)

def sources(ledger):
    with ledger.db() as db:
        batches=db.execute('SELECT hash,config FROM batches ORDER BY confirmed IS NOT NULL DESC,created DESC').fetchall()
    found={}
    for h,config in batches:
        cfg=json.loads(config)
        if cfg['profile']=='pnl_reference' and cfg['sheet']=='Scrip Level':continue
        if h not in found and cfg['profile'].startswith(('groww_','pnl_reference')):
            found[h]=cfg
    return found


def rebuild(ledger,funding,bank_transfers):
    if funding not in ('bank','broker') or not bank_transfers:
        raise ValueError('Identify fund funding and confirm broker bank transfer classifications')
    docs=sources(ledger)
    if not docs:raise ValueError('Stage the native Groww workbooks first')
    records=[]; controls=[]; receipts=[]; unresolved=[]; trades=defaultdict(Decimal); bills=[]; postings=[]
    def event(src,sheet,n,k,dt,**values):
        r=dict(kind=k,date=dt,account='Groww',source_hash=src,sheet=sheet,source_row=n,
               id=digest(encoded([src,sheet,n,k,dt,values]).encode()),**values)
        records.append(r)
        return r
    def control(src,sheet,n,dt,label,value,scope):
        controls.append(dict(source=src,sheet=sheet,row=n,date=dt,label=label,value=str(value),scope=scope))
    order_dates=[]; positions=set()
    # Parse order coverage before filling either side of a reported lot.
    covered=defaultdict(Decimal)
    order_start=None
    for h,c in sorted(docs.items()):
        if c['profile']!='groww_stock_orders':continue
        _,_,rows=table(ledger.bytes(h),c['sheet'])
        for row in rows[:c['header']]:
            dates=re.findall(r'\d{2}-\d{2}-\d{4}',str(row))
            if len(dates)>=2:order_start=min(filter(None,[order_start,day(dates[0])]))
        for r in rows[c['header']:]:
            if len(r)<10 or r[9].lower()!='executed':continue
            dt=day(r[8]);order_dates.append(dt);positions.add(r[2])
            covered[dt,r[2],r[3].lower()]+=number(r[4])
            trades[dt]+=(1 if r[3]=='SELL' else -1)*number(r[5])
    if order_dates and not order_start:order_start=min(order_dates)
    def confirm(h,c,**options):
        opts={**c.get('options',{}),**options,'reconstruction_version':1}
        p=ledger.preview(h,c['sheet'],c['header'],c['profile'],options=opts)
        receipt=ledger.confirm(p['id'])
        receipts.append(dict(file=h,sheet=c['sheet'],profile=c['profile'],id=p['id'],counts=receipt['counts']))
    for h,c in sorted(docs.items()):
        p=c['profile'];sheet=c['sheet'];raw=ledger.bytes(h)
        _,_,rows=table(raw,sheet);end=c['options'].get('date','')
        overrides={};detail=rows[c['header']:]
        if p=='groww_stock_orders':
            for n,r in enumerate(detail,c['header']+1):
                if len(r)>=10:
                    overrides[str(n)]={'funding':'posted','wrapper':'etf' if r[2].startswith('INF') else 'stock'}
            confirm(h,c,overrides=overrides)
        elif p=='groww_fund_orders':
            confirm(h,c,funding=funding)
        elif p=='groww_balance':
            valid=[(n,r) for n,r in enumerate(detail,c['header']+1) if len(r)>=12 and r[6]]
            forward=all(number(b[11])-number(a[11])==number(b[10])-number(b[9]) for (_,a),(_,b) in zip(valid,valid[1:]))
            ordered=valid if forward else valid[::-1]
            earlier=None
            for n,r in ordered:
                dt=day(r[0]);delta=number(r[10])-number(r[9]);bal=number(r[11]);seg=r[3].upper()
                expected=earlier+delta if earlier is not None else bal
                postings.append(dict(date=dt,row=n,source=h,segment=seg,change=str(delta),
                                     observed=str(bal),replayed=str(expected),difference=str(expected-bal)))
                if earlier is None:
                    event(h,sheet,n,'opening_cash',dt,amount=str(bal-delta),coverage='broker opening')
                elif abs(earlier+delta-bal)>CENT:
                    unresolved.append(dict(date=dt,source=h,row=n,reason='Running balance chain differs',difference=str(earlier+delta-bal)))
                earlier=expected
                if seg in ('UPI','GROWW_UPI','RAZORPAY_DEPOSIT') and delta>0:kind='deposit'
                elif seg in ('GROWW_WITHDRAW','STOCK_PAYOUT') and delta<0:kind='withdrawal'
                elif seg in ('DDPI_CHARGES','DELAYED_PAYMENT_CHARGES') and delta<0:kind='fee'
                else:kind='reference'
                overrides[str(n)]={'kind':kind}
                if kind=='reference':
                    if seg=='STOCKS_SETTLEMENT':bills.append((h,sheet,n,r))
                    else:
                        event(h,sheet,n,'broker_posting',dt,amount=str(delta),status='Unclassified '+seg)
                        unresolved.append(dict(date=dt,row=n,source=h,reason='Unclassified cash posting '+seg,amount=str(delta)))
            if ordered:control(h,sheet,ordered[-1][0],day(ordered[-1][1][0]),'Closing broker cash',earlier,'Cash')
            confirm(h,c,overrides=overrides)
        elif p in ('groww_stock_holdings','groww_fund_holdings'):
            confirm(h,c)
            for n,r in enumerate(rows[:c['header']],1):
                if r and r[0] in ('Invested Value','Closing Value','Unrealised P&L'):
                    control(h,sheet,n,end,r[0],number(r[1]),'Listed holdings')
                if r and r[0]=='Total Investments':
                    for label,v in zip(r[:5],rows[n][:5]):control(h,sheet,n+1,end,label,v,'Funds')
            if p=='groww_stock_holdings':
                cost=sum(number(r[4]) for r in detail if len(r)>=8)
                control(h,sheet,c['header']+1,end,'Sum of displayed buy values',cost,'Listed holdings')
        elif p=='pnl_reference':
            confirm(h,c)
            for s in table(raw,sheet)[0]:
                if s!=sheet:
                    meta,_=inspect(raw,s)
                    confirm(h,dict(c,sheet=s,header=meta['header']))
            mode=None;lot_totals=defaultdict(Decimal);all_lots=defaultdict(list);open_lots=defaultdict(list)
            for n,r in enumerate(rows,1):
                if not r:continue
                if r[0] in ('Realised trades','Unrealised trades'):mode=r[0];continue
                if mode is None and len(r)>1:
                    if r[0] in ('Realised P&L','Unrealised P&L','Total'):
                        control(h,sheet,n,end,'Reported charges' if r[0]=='Total' else r[0],number(r[1]),'Stock P&L')
                    continue
                if len(r)<10 or not re.fullmatch(r'IN[A-Z0-9]{10}',r[1]):continue
                i=r[1];units=number(r[2]);lot_totals[mode]+=number(r[9])
                if mode=='Unrealised trades':
                    lot_totals['Open lot cost']+=number(r[5])
                    open_lots[i].append((n,units,number(r[5])))
                for side,offset in [('buy',3)]+([('sell',6)] if mode=='Realised trades' else []):
                    dt=day(r[offset])
                    all_lots[dt,i,side].append((n,r,offset))
            for (dt,i,side),parts in all_lots.items():
                qty=sum(number(r[2]) for _,r,_ in parts)
                if covered[dt,i,side]:
                    continue # Broker lots can reflect later corporate-action units.
                if order_start and dt<order_start:
                    for n,r,offset in parts:
                        if len(r)>10 and 'credit from' in r[10].lower():continue
                        amount=number(r[offset+2])
                        event(h,sheet,n,side,dt,instrument=i,name=r[0],wrapper='stock',quantity=r[2],
                              amount=str(amount),price=r[offset+1],funding='posted',time='09:15:00' if side=='buy' else '15:30:00')
                        trades[dt]+=(1 if side=='sell' else -1)*amount
                    continue
                if not any('credit from' in r[-1].lower() for _,r,_ in parts):
                    unresolved.append(dict(date=dt,instrument=i,row=parts[0][0],source=h,reason='Lot side lacks matching execution',units=str(qty)))
            for label,v in lot_totals.items():control(h,sheet,c['header'],end,label,v,'Detailed lots')
            for i,items in open_lots.items():
                controls.append(dict(source=h,sheet=sheet,row=items[0][0],rows=[n for n,_,_ in items],date=end,instrument=i,
                                     label='Open acquisition basis',scope='FIFO lots',value=str(sum(x for _,_,x in items)),units=str(sum(q for _,q,_ in items))))
    # Resolve aggregate bills against a unique trade-day gross. The difference is
    # an observed settlement residual; only contract notes can attribute individual fees.
    used=set()
    for h,sheet,n,r in sorted(bills,key=lambda entry:day(entry[3][0])):
        dt=day(r[0]);settled=day(r[1]);net=number(r[10])-number(r[9])
        candidates=[]
        for trade,gross in trades.items():
            lag=(date.fromisoformat(dt)-date.fromisoformat(trade)).days
            residual=gross-net
            if trade not in used and 0<=lag<=3 and 0<=residual<=max(Decimal('80'),abs(gross)*Decimal('.025')):
                candidates.append((residual,lag,trade))
        candidates.sort()
        matched=bool(candidates and (len(candidates)==1 or candidates[0][0]!=candidates[1][0]))
        trade=candidates[0][2] if matched else dt
        if matched:used.add(trade)
        else:unresolved.append(dict(date=dt,row=n,source=h,reason='Settlement bill has no unique gross-trade match',amount=str(net)))
        event(h,sheet,n,'broker_posting',trade,amount=str(net),settlement=settled,posting_date=dt,
              status='Matched bill' if matched else 'Unlinked bill',residual=str(candidates[0][0]) if matched else None)
    for dt in sorted(set(trades)-used):
        unresolved.append(dict(date=dt,reason='Trade cash funding or bill match is unresolved',amount=str(trades[dt])))
    for a in ACTIONS:
        if a['instrument'] in positions:
            records.append(dict(a,id=digest(encoded(a).encode()),account='Groww',wrapper='stock'))
    with ledger.db() as db:
        balances=defaultdict(Decimal);evidence=defaultdict(list)
        for receipt in receipts:
            if receipt['profile']=='groww_fund_orders':
                for row in db.execute("SELECT num,record FROM rows WHERE batch=? AND record IS NOT NULL AND outcome IN ('accepted','matched')",(receipt['id'],)):
                    r=json.loads(row[1])
                    if r['kind'] not in ('buy','sell'):continue
                    i=r['instrument'];change=number(r['quantity'])*(1 if r['kind']=='buy' else -1)
                    balances[i]+=change
                    evidence[i].append(dict(date=r['date'],source=receipt['file'],row=row[0],units=str(change)))
            for row in db.execute("SELECT num,raw,reason FROM rows WHERE batch=? AND outcome IN ('deferred','rejected')",(receipt['id'],)):
                cells=json.loads(row[1])
                dt=day(cells[5]) if receipt['profile']=='groww_fund_orders' and len(cells)>5 else ''
                unresolved.append(dict(date=dt,source=receipt['file'],row=row[0],reason=row[2]))
        for i,units in balances.items():
            if units>=0:continue
            path=sorted(evidence[i],key=lambda r:(r['date'],r['row']))
            running=ZERO;first=None
            for item in path:
                running+=number(item['units'])
                if running<0 and first is None:first=item['date']
            unresolved.append(dict(date=path[-1]['date'],first_deficit=first,instrument=i,units=str(-units),
                                   source=path[-1]['source'],row=path[-1]['row'],source_rows=path,
                                   reason='Reported redemptions exceed supported acquisitions'))
    report=dict(version=1,receipts=receipts,controls=controls,records=records,exceptions=unresolved,postings=postings)
    key=digest(encoded(report).encode())
    with ledger.db(True) as c:
        c.execute('CREATE TABLE IF NOT EXISTS reconstructions(id TEXT PRIMARY KEY,created TEXT,body TEXT)')
        c.execute('INSERT OR IGNORE INTO reconstructions VALUES(?,?,?)',(key,now(),encoded(report)))
    return dict(id=key,files=len(docs),batches=len(receipts),controls=len(controls),exceptions=len(unresolved))


def latest(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='reconstructions'").fetchone():return {}
    row=db.execute('SELECT id,body FROM reconstructions ORDER BY rowid DESC LIMIT 1').fetchone()
    return dict(json.loads(row[1]),id=row[0]) if row else {}


def observe(ledger, image, observation):
    """Attach a local transcription to the exact screenshot bytes."""
    if not (image.startswith(b'\xff\xd8\xff') or image.startswith(b'\x89PNG\r\n\x1a\n')):
        raise ValueError('Select a PNG or JPEG observation')
    day(observation['date'])
    body=dict(observation,source=ledger.file(image))
    key=digest(encoded(body).encode())
    with ledger.db(True) as c:
        c.execute('CREATE TABLE IF NOT EXISTS broker_observations(id TEXT PRIMARY KEY,body TEXT)')
        c.execute('INSERT OR IGNORE INTO broker_observations VALUES(?,?)',(key,encoded(body)))
    return key


def write_audit(ledger, report):
    """Concise private companion to the complete immutable replay manifest."""
    def money(v):return 'unavailable' if v is None else f'₹{v:,.2f}'
    audit=report['reconstruction'];series=report['history']['series'];s=report['overview']
    lines=['# Personal portfolio reconciliation', '',
           f"At {report['as_of']}, the reconstructed account value is {money(s['nav'])} across {len(report['holdings'])} holdings. Settled cash is {money(s['cash'])}.",
           '',f"Whole-account values are available on {sum(p['nav'] is not None for p in series)} of {len(series)} dated observations. The remainder retain their coverage reasons.",
           '', '## Dated broker controls','','|Date|Scope|Measure|Reported value|Worksheet row|','|---|---|---|---:|---|']
    for r in audit['controls']:lines.append(f"|{r['date']}|{r['scope']}|{r['label']}|{r['value']}|{r['sheet']} {r['row']}|")
    lines+=['','The sum of the displayed listed holding costs and the detailed open lots are independent controls. Broker cash postings follow the statement sequence. Settled cash follows settlement dates.',
            '', '## Bank and settlement reconciliation','']
    posts=audit.get('postings',[])
    lines.append(f"{sum(number(p['difference'])==0 for p in posts)} of {len(posts)} posting balances agree with the replay of debits and credits. The first posting establishes the opening cash control.")
    lines+=['','## Earliest supported valuations','']+[f"- {k.replace('_',' ')} · {v}" for k,v in report['history']['earliest'].items()]
    lines+=['','## Unresolved evidence','','|Date|Issue|Instrument|INR or units|Source row|','|---|---|---|---:|---|']
    for r in audit['exceptions']:lines.append(f"|{r['date']}|{r['reason']}|{r.get('instrument','')}|{r.get('units',r.get('amount',''))}|{r.get('row','')}|")
    lines+=['','## Dated positions','','|Holding|Units|Mark|Current value|Open cost|','|---|---:|---:|---:|---:|']
    for h in report['holdings']:lines.append(f"|{h['name']}|{h['units']}|{h['mark_date']}|{money(h['value'])}|{money(h['basis'])}|")
    lines+=['','The full private report retains the cash checks, source hashes and rows, screenshot observations, and daily reasons for gaps.']
    target=ledger.root/('reconciliation-'+report['as_of']+'-'+digest(encoded(report).encode())[:12]+'.md')
    target.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return target
