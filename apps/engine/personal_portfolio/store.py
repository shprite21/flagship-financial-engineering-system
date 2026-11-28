"""Transactional source archive, review queue and append-only account records."""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .imports import Deferred, PROFILES, VERSION, inspect, normalize

def encoded(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def now():
    return datetime.now(timezone.utc).isoformat()

def location():
    return Path(os.environ.get('Q_PERSONAL_DATA',Path(__file__).resolve().parents[3]/'.data/personal-portfolio'))

SCHEMA="""
CREATE TABLE IF NOT EXISTS files(hash TEXT PRIMARY KEY, bytes BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY,hash TEXT NOT NULL REFERENCES files,config TEXT NOT NULL,created TEXT NOT NULL,confirmed TEXT);
CREATE TABLE IF NOT EXISTS rows(batch TEXT NOT NULL REFERENCES batches,num INTEGER NOT NULL,raw TEXT NOT NULL,record TEXT,outcome TEXT NOT NULL,reason TEXT NOT NULL,event TEXT,PRIMARY KEY(batch,num));
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,kind TEXT NOT NULL,identity TEXT,signature TEXT NOT NULL,body TEXT NOT NULL,batch TEXT NOT NULL,num INTEGER NOT NULL,created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS identities ON events(identity) WHERE identity IS NOT NULL;
CREATE INDEX IF NOT EXISTS signatures ON events(signature);
CREATE INDEX IF NOT EXISTS corroboration ON rows(event,outcome);
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY,created TEXT NOT NULL,body TEXT NOT NULL,manifest TEXT NOT NULL,markdown TEXT NOT NULL);
CREATE VIEW IF NOT EXISTS portfolio_orders AS SELECT * FROM events WHERE kind IN ('order','executed_order');
CREATE VIEW IF NOT EXISTS portfolio_fills AS SELECT * FROM events WHERE kind IN ('buy','sell');
CREATE VIEW IF NOT EXISTS portfolio_statements AS SELECT * FROM events WHERE kind IN ('holding','cash_snapshot','unsettled_snapshot','value_snapshot');
CREATE TRIGGER IF NOT EXISTS immutable_event BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'Immutable economic record'); END;
CREATE TRIGGER IF NOT EXISTS permanent_event BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'Immutable economic record'); END;
"""

def keys(r):
    k=r['kind']
    parts=[k,r['account']]
    identity=None
    if k in ('buy','sell') and r.get('fill_id'): identity=['fill',r['account'],r['fill_id']]
    elif k in ('order','executed_order') and r.get('order_id'): identity=parts+[r['order_id']]
    elif k in ('mark','return_level','benchmark','factor','classification','disclosure','session'):
        identity=parts+[r['date'],r.get('instrument'),r.get('published'),r.get('underlying')]
    elif k in ('transfer_in','transfer_out') and r.get('reference'):
        identity=['covered_transfer',*sorted([r['account'],r['counterparty']]),r['reference']]
    elif k not in ('buy','sell','holding','reference','reversal') and r.get('reference'): identity=parts+[r['reference']]
    elif k=='reversal': identity=parts+[r['reference']]
    # Only strong IDs may collapse records automatically. Keep real same-price fills.
    sig=[k,r['account'],r.get('date'),r.get('instrument'),r.get('folio','')]
    for key in ('quantity','amount','price'):
        val=r.get(key)
        sig.append(str(Decimal(val).normalize()) if val is not None else None)
    return encoded(identity) if identity else None,encoded(sig)

def compatible(a,b):
    if {a['kind'],b['kind']}=={'transfer_in','transfer_out'}:
        return (a['account']==b.get('counterparty') and b['account']==a.get('counterparty') and
                all(a.get(k)==b.get(k) for k in ('date','instrument','folio','amount','quantity')))
    if a['kind']=='strategy_definition' and a.get('definition')!=b.get('definition'): return False
    if a['kind'] in ('classification','disclosure','factor','benchmark','tag','mark','return_level'):
        if any(a.get(k)!=b.get(k) for k in ('asset_class','sector','market_cap','wrapper','convention','underlying','weight','tag')): return False
    for key in ('kind','side','account','instrument','date','quantity','amount','price','fees','taxes','settlement','funding','folio'):
        if key in a and key in b:
            if key in ('quantity','amount','price','fees','taxes'):
                if Decimal(a[key])!=Decimal(b[key]): return False
            elif a[key]!=b[key]: return False
    return True

def enrich(record,evidence):
    if record['kind'] in ('buy','sell','executed_order'):
        for key in ('fees','taxes','settlement','folio','name','wrapper','time','timestamp_utc','symbol','exchange','order_id'):
            if key not in record and evidence.get(key): record[key]=evidence[key]
        sign=1 if record.get('side',record['kind'])=='sell' else -1
        record['net_amount']=format(sign*Decimal(record['amount'])-Decimal(record.get('fees','0'))-Decimal(record.get('taxes','0')),'f')
    return record

def confirmed_records(c):
    records={r['id']:dict(json.loads(r['body']),id=r['id'],batch=r['batch'],source_row=r['num'],recorded=r['created'],sources=[(r['batch'],r['num'])])
             for r in c.execute('SELECT * FROM events ORDER BY rowid')}
    for row in c.execute("""SELECT event,batch,num,record FROM rows JOIN batches ON batches.id=rows.batch
        WHERE confirmed IS NOT NULL AND outcome='matched' AND event IS NOT NULL AND record IS NOT NULL ORDER BY rows.rowid"""):
        target=records[row['event']]
        enrich(target,json.loads(row['record']))
        target['sources'].append((row['batch'],row['num']))
    return list(records.values())

def existing(c,row):
    record=json.loads(row['body'])
    for item in c.execute("""SELECT record FROM rows JOIN batches ON batches.id=rows.batch
            WHERE confirmed IS NOT NULL AND event=? AND outcome='matched' AND record IS NOT NULL ORDER BY rows.rowid""",(row['id'],)):
        enrich(record,json.loads(item[0]))
    return record

class Ledger:
    def __init__(self,root=None):
        self.root=Path(root) if root else location()
        self.root.mkdir(exist_ok=True,parents=True)
        self.path=self.root/'ledger.sqlite'
        with self.db() as c: c.executescript(SCHEMA)

    @contextmanager
    def db(self,write=False):
        c=sqlite3.connect(self.path,timeout=30)
        c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON')
            if write: c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        finally: c.close()

    def file(self,raw):
        h=digest(raw)
        with self.db(True) as c: c.execute('INSERT OR IGNORE INTO files VALUES(?,?)',(h,raw))
        return h

    def bytes(self,h):
        with self.db() as c: row=c.execute('SELECT bytes FROM files WHERE hash=?',(h,)).fetchone()
        if row is None: raise ValueError('Upload unavailable')
        return row[0]

    def preview(self,h,sheet='',header=0,profile=None,mapping=None,options=None):
        meta,data=inspect(self.bytes(h),sheet,header)
        p=profile or meta['profile']
        if p not in PROFILES: raise ValueError('Select a supported source profile')
        m=mapping if mapping is not None else meta['mapping']
        opts=options or {}
        if any(k not in meta['fields'] or v not in meta['columns'] for k,v in m.items()): raise ValueError('Invalid column mapping')
        config=dict(version=VERSION,sheet=meta['sheet'],header=meta['header'],profile=p,mapping=m,options=opts)
        batch=digest(encoded([h,config]).encode())
        with self.db(True) as c:
            if not c.execute('SELECT 1 FROM batches WHERE id=?',(batch,)).fetchone():
                c.execute('INSERT INTO batches VALUES(?,?,?,?,NULL)',(batch,h,encoded(config),now()))
                seen={}
                for n,vals in enumerate(data,meta['header']+1):
                    if not any(str(v).strip() for v in vals): continue
                    original=dict(zip(meta['columns'],vals))
                    mapped={k:original.get(col,'') for k,col in m.items()}
                    rec=None
                    try:
                        override=opts.get('overrides',{}).get(str(n),{})
                        if any(k not in meta['fields'] for k in override): raise ValueError('Unknown correction field')
                        mapped.update(override)
                        if not mapped.get('instrument') and mapped.get('reference') and mapped.get('kind') in ('buy','sell'):
                            ids=c.execute("""SELECT DISTINCT json_extract(body,'$.instrument') FROM events WHERE kind='executed_order'
                                AND json_extract(body,'$.account')=? AND json_extract(body,'$.order_id')=? AND json_extract(body,'$.date')=?""",
                                (mapped.get('account') or opts.get('account','Groww'),mapped['reference'],mapped.get('date'))).fetchall()
                            if len(ids)==1:mapped['instrument']=ids[0][0]
                        marker=str(vals[0]).strip().lower() if vals else ''
                        if (p=='groww_fund_orders' and marker=='no transactions found') or (p=='groww_balance' and marker.startswith('note -') and not any(vals[1:])):
                            rec=dict(kind='reference',date=opts.get('date',''),account=opts.get('account','Groww'),status='Empty reporting period' if p=='groww_fund_orders' else 'Statement footer')
                        else:
                            rec=normalize(mapped,p,opts)
                        outcome,reason,event=self.resolve(c,rec,batch,h,n,config)
                        ident,_=keys(rec)
                        if ident and ident in seen and outcome=='accepted':
                            outcome='matched' if compatible(seen[ident],rec) else 'deferred'
                            reason='Repeated or conflicting identifier within this worksheet'
                        if ident: seen[ident]=rec
                    except (Deferred,ValueError) as e:
                        outcome='deferred' if isinstance(e,Deferred) else 'rejected'
                        reason=str(e)
                        event=None
                    c.execute('INSERT INTO rows VALUES(?,?,?,?,?,?,?)',(batch,n,encoded(vals),encoded(rec) if rec else None,outcome,reason,event))
        return self.receipt(batch)

    @staticmethod
    def resolve(c,r,batch,h,n,config):
        # Remapping a previously accepted source row cannot add a second economic event.
        same=c.execute("""SELECT e.id,e.body FROM events e JOIN batches b ON b.id=e.batch
            WHERE b.hash=? AND e.num=? AND json_extract(b.config,'$.sheet')=? AND NOT EXISTS
            (SELECT 1 FROM events rev WHERE rev.kind='reversal' AND json_extract(rev.body,'$.reference')=e.id)""",(h,n,config['sheet'])).fetchone()
        if same:
            if compatible(existing(c,same),r): return 'matched','Same original worksheet row',same['id']
            return 'deferred','Previously confirmed source row differs. Reverse and replace explicitly.',same['id']
        ident,sig=keys(r)
        if ident:
            old=c.execute("""SELECT id,body FROM events e WHERE identity=? AND NOT EXISTS
                (SELECT 1 FROM events rev WHERE rev.kind='reversal' AND json_extract(rev.body,'$.reference')=e.id)""",(ident,)).fetchone()
            if old:
                if compatible(existing(c,old),r): return 'matched','Matching source identifier; compatible fill details corroborate the economic event',old['id']
                return 'deferred','Conflicting economics for an existing identifier',old['id']
        if r['kind']=='tag' and r.get('frozen') and not c.execute("""SELECT 1 FROM events WHERE kind='strategy_definition'
            AND json_extract(body,'$.reference')=? AND json_extract(body,'$.account')=? AND json_extract(body,'$.tag')=?""",
            (r.get('reference'),r['account'],r['tag'])).fetchone():
            return 'deferred','Confirm the immutable strategy definition before assigning actual activity',None
        if r['kind']=='reversal':
            old=c.execute('SELECT kind,body FROM events WHERE id=?',(r.get('reference'),)).fetchone()
            if not old or old['kind']=='reversal' or json.loads(old['body'])['account']!=r['account'] or json.loads(old['body'])['date']>r['date']: return 'deferred','Unknown or ineligible reversal target',None
        if r['kind'] in ('buy','sell','deposit','withdrawal','fee','dividend','tax','interest','coupon'):
            old=c.execute('SELECT id,body FROM events WHERE signature=? AND batch!=?',(sig,batch)).fetchall()
            if any(not ident or not keys(json.loads(o['body']))[0] for o in old):
                return 'deferred','Possible duplicate across sources. Supply independent identifiers or review the original.',None
        return 'accepted','Ready for confirmation',None

    def confirm(self,batch):
        with self.db(True) as c:
            b=c.execute('SELECT * FROM batches WHERE id=?',(batch,)).fetchone()
            if not b: raise ValueError('Preview the file first')
            if not b['confirmed']:
                if json.loads(b['config'])['version']!=VERSION: raise ValueError('Preview this worksheet again with the current parser before confirming')
                c.execute('UPDATE batches SET confirmed=? WHERE id=?',(now(),batch))
                c.execute('UPDATE rows SET event=NULL WHERE batch=?',(batch,))
                for row in c.execute('SELECT * FROM rows WHERE batch=? ORDER BY num',(batch,)).fetchall():
                    if not row['record']: continue
                    r=json.loads(row['record'])
                    result,reason,event=self.resolve(c,r,batch,b['hash'],row['num'],json.loads(b['config']))
                    if result=='accepted':
                        event=digest(encoded([batch,row['num']]).encode())
                        ident,sig=keys(r)
                        c.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?)',(event,r['kind'],ident,sig,row['record'],batch,row['num'],now()))
                        reason='Confirmed'
                    c.execute('UPDATE rows SET outcome=?,reason=?,event=? WHERE batch=? AND num=?',(result,reason,event,batch,row['num']))
        return self.receipt(batch)

    def receipt(self,batch,offset=0,limit=60):
        with self.db() as c:
            b=c.execute('SELECT id,config,created,confirmed FROM batches WHERE id=?',(batch,)).fetchone()
            if not b: raise ValueError('Unknown batch')
            counts={k:0 for k in ('accepted','matched','deferred','rejected')}
            counts.update(dict(c.execute('SELECT outcome,count(*) FROM rows WHERE batch=? GROUP BY outcome',(batch,))))
            rows=[{**dict(r),'record':json.loads(r['record']) if r['record'] else None,'raw':json.loads(r['raw'])} for r in c.execute('SELECT num,outcome,reason,event,record,raw FROM rows WHERE batch=? ORDER BY num LIMIT ? OFFSET ?',(batch,limit,offset))]
        return {**dict(b),'config':json.loads(b['config']),'counts':counts,'total':sum(counts.values()),'rows':rows}

    def records(self):
        with self.db() as c: return confirmed_records(c)

    def activity(self,category,instrument,through,offset,limit):
        source={'orders':'portfolio_orders','fills':'portfolio_fills','statements':'portfolio_statements','transactions':'events'}[category]
        filters=["(json_extract(body,'$.date')<=? OR ?='')","instr(lower(COALESCE(json_extract(body,'$.instrument'),'')||' '||COALESCE(json_extract(body,'$.name'),'')),lower(?))>0"]
        if category=='transactions': filters.append("kind NOT IN ('mark','return_level','benchmark','classification','disclosure','session','tag','strategy_definition','factor','reference','holding','cash_snapshot','unsettled_snapshot','value_snapshot')")
        scope=' FROM '+source+' WHERE '+' AND '.join(filters)
        values=(through,through,instrument)
        with self.db() as c:
            count=c.execute('SELECT COUNT(*)'+scope,values).fetchone()[0]
            rows=c.execute('SELECT id,batch,num,body'+scope+" ORDER BY json_extract(body,'$.date') DESC,created DESC,num DESC LIMIT ? OFFSET ?",(*values,limit,offset)).fetchall()
            return dict(total=count,rows=[dict(existing(c,r),id=r['id'],batch=r['batch'],source_row=r['num']) for r in rows])

    def batches(self):
        with self.db() as c: return [{**dict(r),'config':json.loads(r['config'])} for r in c.execute(
            """SELECT id,config,created,confirmed FROM batches WHERE confirmed IS NOT NULL OR json_extract(config,'$.version')=? ORDER BY created DESC LIMIT 150""",(VERSION,))]

    def inputs(self):
        with self.db() as c: return [dict(r) for r in c.execute('SELECT id,hash,config,confirmed FROM batches WHERE confirmed IS NOT NULL ORDER BY id')]
