"""Private, resumable archive of public INR valuation records. All joins happen locally."""
import csv
import gzip
import io
import json
import re
import sqlite3
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import requests

from .imports import day, norm, number
from .store import digest, encoded

ARCHIVES = 'https://archives.nseindia.com'
BSE = 'https://www.bseindia.com/download/BhavCopy/Equity/'
AMFI = 'https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx'
TRI = 'https://www.niftyindices.com/BackPage/getTotalReturnIndexString'


def database(root):
    db = sqlite3.connect(Path(root) / 'historical-marks.sqlite', timeout=45)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS pages(key TEXT PRIMARY KEY,url TEXT,sha TEXT,bytes BLOB);
    CREATE TABLE IF NOT EXISTS observations(provider TEXT,day TEXT,instrument TEXT,kind TEXT,
        price TEXT, page TEXT, rownum INTEGER, PRIMARY KEY(provider,day,instrument,kind));
    CREATE TABLE IF NOT EXISTS scans(key TEXT,universe TEXT,PRIMARY KEY(key,universe));
    """)
    return db


def csv_rows(raw):
    if raw.startswith(b'PK'):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = [x for x in z.infolist() if x.filename.lower().endswith('.csv')]
            if len(entries) != 1 or entries[0].file_size > 32_000_000:
                raise ValueError('Unexpected exchange archive')
            raw = z.read(entries[0])
    return csv.DictReader(io.StringIO(raw.decode('utf-8-sig',errors='replace')))


def plan_key(name):
    # Administrative words vary between the broker and AMFI. Enforce plan/option separately.
    name=re.sub(r'\bfund of funds?\b','fof',norm(name))
    return tuple(sorted(w for w in name.split() if w not in
                        {'plan','option','fund','direct','growth','the','cumulative'}))


def parse_page(provider, raw, left, right, listed, funds):
    if provider in ('NSE','BSE'):
        rows = csv_rows(raw)
        if provider=='BSE' and 'ISIN_CODE' in (rows.fieldnames or []):
            return [(left,r['ISIN_CODE'].strip(),'mark',str(number(r['CLOSE'])),n)
                    for n,r in enumerate(rows,2) if r['ISIN_CODE'].strip() in listed and number(r['CLOSE'])>0]
        modern = 'TradDt' in (rows.fieldnames or [])
        if 'ISIN' not in (rows.fieldnames or []):
            raise ValueError('Missing exchange ISIN column')
        selected = {}; verified_dates={}
        for n,r in enumerate(rows,2):
            stamp,isin,price = (r['TradDt'],r['ISIN'],r['ClsPric']) if modern else (r['TIMESTAMP'],r['ISIN'],r['CLOSE'])
            if stamp not in verified_dates:verified_dates[stamp]=day(stamp)
            if verified_dates[stamp] != left: raise ValueError('Exchange file date mismatch')
            if isin.strip() not in listed: continue
            if modern and r.get('FinInstrmTp') not in ('STK','ETF','') and provider=='NSE': continue
            rank = 0 if (r.get('SctySrs') or r.get('SERIES','')).strip()=='EQ' else 1
            key=isin.strip()
            if key not in selected or rank<selected[key][0]:
                if number(price)>0: selected[key]=(rank,str(number(price)),n)
        return [(left,i,'mark',p,n) for i,(_,p,n) in selected.items()]
    if provider=='AMFI':
        rows=csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter=';')
        if next(rows,[])[:2]!=['Scheme Code','NAV Name']: raise ValueError('Missing AMFI columns')
        candidates=defaultdict(lambda:defaultdict(list))
        for n,r in enumerate(rows,2):
            if len(r)!=8:continue
            label=norm(r[1]).split()
            if 'idcw' in label or 'dividend' in label or 'regular' in label:continue
            if r[2]!='Direct Plan' and not (not r[2] and 'direct' in label):continue
            # The AMC plan master identifies this AMFI code/ISIN as Direct Growth
            # https://www.motilaloswalmf.com/mutual-funds/motilal-oswal-bse-enhanced-value-index-fund
            verified_growth=(r[0],r[4])==('150518','INF247L01BF2')
            if norm(r[3]) not in ('growth','growth option','cumulative') and not (not r[3] and ('growth' in label or verified_growth)):continue
            key=plan_key(r[1])
            if key not in funds:continue
            dt=day(r[7])
            if not left<=dt<=right or number(r[6])<=0: raise ValueError('Unexpected AMFI observation')
            candidates[key][r[0]].append((dt,funds[key],'mark',r[6],n))
        return [row for codes in candidates.values() if len(codes)==1 for rows in codes.values() for row in rows]
    body=json.loads(raw)
    rows=body if isinstance(body,list) else body['d']
    if isinstance(rows,str):rows=json.loads(rows)
    out=[]
    for n,r in enumerate(rows,1):
        dt=day(r.get('Date') or r.get('HistoricalDate') or r.get('IndexDate'))
        price=r.get('TotalReturnsIndex') or r.get('Total Returns Index') or r.get('TotalReturnIndex')
        if not left<=dt<=right or number(price)<=0:raise ValueError('Unexpected TRI observation')
        out.append((dt,provider+' TRI','benchmark',str(number(price)),n))
    if not out:raise ValueError('No TRI observations')
    return out


def requests_for(start,end,listed,funds):
    cursor=start
    while cursor<=end:
        # Special Saturday/Sunday sessions are possible. The exchange file establishes a session.
        ds=cursor.strftime('%Y%m%d')
        old=cursor<date(2024,7,8)
        url=(ARCHIVES+'/content/historical/EQUITIES/'+cursor.strftime('%Y/%b/cm%d%b%Y').upper()+'bhav.csv.zip'
             if old else ARCHIVES+'/content/cm/BhavCopy_NSE_CM_0_0_0_'+ds+'_F_0000.csv.zip')
        url=url.replace('/CM','/cm')
        if listed: yield ('NSE',cursor,cursor,url,None)
        cursor+=timedelta(days=1)
    cursor=start
    while cursor<=end and funds:
        right=min(end,cursor+timedelta(days=13))
        yield ('AMFI',cursor,right,AMFI+'?frmdt='+cursor.strftime('%d-%b-%Y')+'&todt='+right.strftime('%d-%b-%Y'),None)
        cursor=right+timedelta(days=1)
    for name in ('NIFTY 50','NIFTY 500'):
        cursor=start
        while cursor<=end:
            right=min(end,cursor+timedelta(days=360))
            info=dict(name=name,startDate=cursor.strftime('%d-%b-%Y'),endDate=right.strftime('%d-%b-%Y'),indexName=name)
            yield (name,cursor,right,TRI,{'cinfo':str(info)})
            cursor=right+timedelta(days=1)


def backfill(root,start,end,listed,funds,bse_needed=None):
    start,end=map(date.fromisoformat,(start,end))
    if start>end or (end-start).days>7305:raise ValueError('Choose a valid history period of up to 20 years')
    failures=defaultdict(list)
    universe=digest(encoded([2,sorted(listed),sorted(funds.items(),key=str)]).encode())
    db=database(root)
    def acquire(task):
        provider,left,right,url,body=task
        key=f'{provider}:{left}:{right}'
        conn=sqlite3.connect(Path(root)/'historical-marks.sqlite',timeout=45)
        try:
            if conn.execute('SELECT 1 FROM scans WHERE key=? AND universe=?',(key,universe)).fetchone():return
            page=conn.execute('SELECT bytes FROM pages WHERE key=?',(key,)).fetchone()
            if page:raw=gzip.decompress(page[0])
            else:
                headers={'User-Agent':'Mozilla/5.0','Referer':'https://www.niftyindices.com/reports/historical-data' if body else url.split('?',1)[0]}
                with requests.request('POST' if body else 'GET',url,json=body,headers=headers,stream=True,timeout=(4,14)) as response:
                    response.raise_for_status()
                    buf=bytearray()
                    for chunk in response.iter_content(128*1024):
                        buf.extend(chunk)
                        if len(buf)>32_000_000:raise ValueError('Source exceeds size limit')
                    raw=bytes(buf)
            rows=parse_page(provider,raw,left.isoformat(),right.isoformat(),listed,funds)
            if provider in ('NSE','BSE'):rows.append((left.isoformat(),'','session','',0))
            blob=gzip.compress(raw,compresslevel=1,mtime=0) if not page else None
            with conn:
                if not page:conn.execute('INSERT OR IGNORE INTO pages VALUES(?,?,?,?)',(key,url,digest(raw),blob))
                conn.executemany('INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?,?)',
                                 [(provider,d,i,k,p,key,n) for d,i,k,p,n in rows])
                conn.execute('INSERT OR IGNORE INTO scans VALUES(?,?)',(key,universe))
        except (requests.RequestException,ValueError,KeyError,IndexError,zipfile.BadZipFile) as exc:
            return provider,key+': '+str(exc)[:150]
        finally:conn.close()
    def run(tasks):
        with ThreadPoolExecutor(max_workers=5) as pool:
            for item in pool.map(acquire,tasks):
                if item:failures[item[0]].append(item[1])
    try:
        # Start with funds and exchange history; every successful page survives interruption.
        tasks=list(requests_for(start,end,listed,funds))
        tasks.sort(key=lambda t:(t[0]=='NSE',-t[1].toordinal()))
        run(tasks)
        for_bse=[]
        if bse_needed:
            sessions={dt for dt, in db.execute("SELECT DISTINCT day FROM observations WHERE kind IN ('session','benchmark')")}
            for dt,ids in sorted(bse_needed.items()):
                if not ids or dt not in sessions or not start.isoformat()<=dt<=end.isoformat():continue
                known={i for i, in db.execute("SELECT instrument FROM observations WHERE provider='NSE' AND day=?",(dt,))}
                if set(ids)-known:
                    d=date.fromisoformat(dt)
                    filename=('BhavCopy_BSE_CM_0_0_0_'+d.strftime('%Y%m%d')+'_F_0000.CSV' if dt>='2024-07-08'
                              else 'EQ_ISINCODE_'+d.strftime('%d%m%y')+'.zip')
                    for_bse.append(('BSE',d,d,BSE+filename,None))
        run(for_bse)
        summary=dict(counts=dict(db.execute('SELECT provider,count(*) FROM observations GROUP BY provider')),failures=dict(failures))
        (Path(root)/'history-download.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
        return {k:{'observations':v,'unavailable_pages':len(failures[k])} for k,v in summary['counts'].items()}
    finally:db.close()


def records(root):
    if not (Path(root)/'historical-marks.sqlite').exists():return []
    db=database(root)
    try:
        rows={}
        for provider,d,i,k,p,page,n,sha in db.execute('SELECT provider,day,instrument,kind,price,page,rownum,sha FROM observations JOIN pages ON key=page ORDER BY provider'):
            # Prefer NSE for dual-listed ISINs, retain the BSE observation in the archive.
            r=dict(date=d,instrument=i,kind=k,account='Groww',reference=page,source_row=n,source_hash=sha,id=f'{page}:{n}')
            if k!='session':r.update(price=p,convention='TRI' if k=='benchmark' else 'nav' if provider=='AMFI' else 'raw')
            if provider=='NSE return':r['convention']='gross return from exchange closes and corporate actions'
            if provider=='AMFI':r['wrapper']='fund'
            rows[d,i,k]=r
            if provider=='AMFI' and k=='mark':
                rows[d,i,'return_level']=dict(r,kind='return_level',id=r['id']+':growth',convention='growth NAV')
        return list(rows.values())
    finally:db.close()


def adjusted_history(ledger,start,end):
    """Build forward gross-return indices from whole-exchange reports, joined locally."""
    from calendar import monthrange
    from decimal import Decimal
    db=database(ledger.root)
    cursor=date.fromisoformat(start).replace(day=1)
    final=date.fromisoformat(end)
    actions=defaultdict(list);months={};failed=[]
    while cursor<=final:
        right=min(final,cursor.replace(day=monthrange(cursor.year,cursor.month)[1]))
        key=f'NSE actions:{cursor}:{right}'
        url='https://www.nseindia.in/api/corporates-corporateActions?index=equities&from_date='+cursor.strftime('%d-%m-%Y')+'&to_date='+right.strftime('%d-%m-%Y')
        try:
            page=db.execute('SELECT bytes FROM pages WHERE key=?',(key,)).fetchone()
            if page:raw=gzip.decompress(page[0])
            else:
                r=requests.get(url,timeout=(5,18),headers={'User-Agent':'Mozilla/5.0'})
                r.raise_for_status();raw=r.content
            rows=json.loads(raw)
            if not isinstance(rows,list) or any('exDate' not in row or 'subject' not in row for row in rows):raise ValueError('Invalid corporate-action archive')
            for row in rows:
                dt=day(row['exDate'])
                if not cursor.isoformat()<=dt<=right.isoformat():raise ValueError('Corporate action outside requested month')
                actions[row.get('isin'),dt].append(row['subject'])
            months[cursor.isoformat()[:7]]=key
            with db:db.execute('INSERT OR IGNORE INTO pages VALUES(?,?,?,?)',(key,url,digest(raw),gzip.compress(raw)))
        except (ValueError,requests.RequestException) as exc:failed.append((key,str(exc)[:100]))
        cursor=right+timedelta(days=1)
    stamps=[r[0] for r in db.execute("SELECT day FROM observations WHERE provider='NSE' AND kind='session' AND day BETWEEN ? AND ? ORDER BY day",(start,end))]
    obs=defaultdict(dict)
    for i,d,p in db.execute("SELECT instrument,day,price FROM observations WHERE provider='NSE' AND kind='mark' AND day BETWEEN ? AND ?",(start,end)):obs[i][d]=number(p)
    output=[]
    for i,prices in obs.items():
        prev=None;level=Decimal(100)
        for dt in stamps:
            close=prices.get(dt);key=months.get(dt[:7]);dividend=Decimal(0);supported=True
            for subject in actions[i,dt]:
                m=re.fullmatch(r'(?:(?:Interim|Final|Special)\s+)?Dividend\s*[-:]?\s*(?:Rs\.?|Re\.?|INR)\s*([\d.]+)\s*/?-?\s*Per\s+(?:Equity\s+)?Share\.?',subject.strip(),re.I)
                if m:dividend+=number(m[1])
                elif subject.strip().lower() not in ('annual general meeting','agm'):supported=False
            if not key or close is None or not supported:
                prev=None;level=Decimal(100);continue
            if prev is not None:level*=((close+dividend)/prev)
            prev=close
            output.append(('NSE return',dt,i,'return_level',str(level.quantize(Decimal('.00000001'))),key,0))
    with db:
        db.execute("DELETE FROM observations WHERE provider='NSE return' AND day BETWEEN ? AND ?",(start,end))
        db.executemany('INSERT INTO observations VALUES(?,?,?,?,?,?,?)',output)
    db.close()
    return dict(observations=len(output),unavailable_months=failed)


