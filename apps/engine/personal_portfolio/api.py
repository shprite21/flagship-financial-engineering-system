"""Local gateway-only portfolio routes. All file bytes and snapshots stay in the private store."""
import csv
import io
import threading
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from .imports import decode, inspect
from .service import analyze, read_inputs, save_report
from .store import Ledger, location
from .sync import GrowwArchive, GrowwClient

router=APIRouter(prefix='/api/portfolio/personal',tags=['Personal portfolio'])
_guard=threading.Lock()
_archive=None

def archive():
    global _archive
    with _guard:
        if _archive is None or _archive.path.parent!=location():
            if _archive is not None: _archive.stop()
            _archive=GrowwArchive(location())
        return _archive

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)

class Upload(Strict):
    data:str=Field(max_length=4_666_668)

class Mapping(Strict):
    file:str=Field(pattern='^[0-9a-f]{64}$')
    sheet:str=Field(default='',max_length=150)
    header:int=Field(default=0,ge=0,le=40000)
    profile:str|None=None
    mapping:dict[str,str]|None=None
    options:dict=Field(default_factory=dict)

class Shock(Strict):
    kind:Literal['market','holding','asset_class','sector']
    change:float=Field(ge=-1,le=100)
    target:str|None=None

class GroupLimit(Strict):
    dimension:Literal['asset_class','sector','market_cap']
    label:str
    maximum:float=Field(ge=0,le=1)

class Execution(Strict):
    sessions:list[date]=Field(default_factory=list,max_length=5000)
    settled_cash:float|None=Field(default=None,ge=0)
    decision_prices:dict[str,float]=Field(default_factory=dict)
    execution_prices:dict[date,dict[str,float]]=Field(default_factory=dict)

class RiskOptions(Strict):
    shocks:list[Shock]|None=Field(default=None,max_length=50)
    group_limits:list[GroupLimit]|None=Field(default=None,max_length=50)
    window:int|None=Field(default=None,ge=20,le=5000)
    max_weight:float|None=Field(default=None,gt=0,le=1)
    shrinkage:float|None=Field(default=None,ge=0,le=1)
    target_volatility:float|None=Field(default=None,ge=0,le=5)
    fee_bps:float|None=Field(default=None,ge=0,lt=10000)
    correlation_spike:float|None=Field(default=None,ge=0,le=1)
    volatility_multiple:float|None=Field(default=None,ge=0,le=10)
    execution:Execution|None=None

class Parameters(Strict):
    as_of:date|None=None
    counterfactual_start:date|None=None
    benchmark:str=Field(default='NIFTY 50 TRI',max_length=180)
    equity_benchmark:Literal['NIFTY 50 TRI','NIFTY 500 TRI']='NIFTY 50 TRI'
    risk_free:float=Field(default=0,gt=-1,le=1)
    downside_target:float=Field(default=0,gt=-1,le=1)
    lookback:int=Field(default=60,ge=2,le=756)
    study_start:date|None=None
    risk_options:RiskOptions=Field(default_factory=RiskOptions)
    policy_blend:dict[str,float]=Field(default_factory=dict,max_length=20)

def bounded(fn,*args):
    from flagship_api import workspace
    ws=workspace()
    with ws.lock:
        if ws.pending>=3: raise HTTPException(429,'Three research calculations are queued or running. Retry after one completes.')
        future=ws.executor.submit(fn,*args)
        ws.pending+=1
    try: return future.result()
    finally:
        with ws.lock: ws.pending-=1

@router.get('/batches')
def batches(): return Ledger().batches()

@router.get('/entries')
def entries(category:Literal['transactions','orders','fills','statements']='transactions',instrument:str=Query('',max_length=300),through:date|None=None,
            offset:int=Query(0,ge=0),limit:int=Query(40,ge=1,le=200)):
    return Ledger().activity(category,instrument,through.isoformat() if through else '',offset,limit)

@router.post('/upload')
def upload(body:Upload):
    raw=decode(body.data)
    meta,_=inspect(raw)
    return dict(file=Ledger().file(raw),**meta)

@router.post('/inspect')
def inspect_sheet(body:Mapping):
    meta,_=inspect(Ledger().bytes(body.file),body.sheet,body.header)
    return dict(file=body.file,**meta)

@router.post('/preview')
def preview(body:Mapping):
    return Ledger().preview(body.file,body.sheet,body.header,body.profile,body.mapping,body.options)

@router.get('/batches/{key}')
def receipt(key:str,offset:int=Query(0,ge=0),limit:int=Query(60,ge=1,le=200)):
    ledger=Ledger()
    r=ledger.receipt(key,offset,limit)
    with ledger.db() as db: r['file']=db.execute('SELECT hash FROM batches WHERE id=?',(key,)).fetchone()[0]
    return r

@router.post('/batches/{key}/confirm')
def confirm(key:str): return Ledger().confirm(key)

@router.post('/view')
def view(params:Parameters): return bounded(analyze,read_inputs(Ledger()),params.model_dump(exclude_none=True,mode='json'))

class Reconstruction(Strict):
    funding:Literal['bank','broker']
    bank_transfers:bool

@router.post('/reconstruct')
def reconstruct(body:Reconstruction):
    from .reconstruction import rebuild
    return bounded(rebuild,Ledger(),body.funding,body.bank_transfers)

class LabRequest(Strict):
    module:Literal['risk','regime','pairs','pricing','dealer']
    as_of:date
    instruments:list[str]=Field(max_length=12)
    assumptions:dict[Literal['strike','rate','volatility','maturity_years'],float]=Field(default_factory=dict)

@router.post('/workbenches')
def personal_workbench(body:LabRequest):
    from .workbench import run
    return bounded(run,Ledger(),body.module,body.as_of.isoformat(),body.instruments,body.assumptions)

@router.get('/workbenches')
def personal_studies():
    from .workbench import registry
    return registry(Ledger()).list('portfolio_study')

@router.get('/workbenches/{key}')
def personal_study(key:str):
    from .workbench import result
    return result(Ledger(),key)

@router.get('/reports')
def reports():
    with Ledger().db() as c: return [dict(r) for r in c.execute('SELECT id,created FROM reports ORDER BY created DESC')]

@router.post('/reports')
def report(params:Parameters): return bounded(save_report,Ledger(),params.model_dump(exclude_none=True,mode='json'))

@router.get('/reports/{key}/{kind}')
def download(key:str,kind:Literal['json','markdown','manifest']):
    col={'json':'body','markdown':'markdown','manifest':'manifest'}[kind]
    with Ledger().db() as c: row=c.execute('SELECT '+col+' FROM reports WHERE id=?',(key,)).fetchone()
    if not row: raise HTTPException(404,'Unknown report')
    ext='md' if kind=='markdown' else 'json'
    return Response(row[0],media_type='text/markdown' if ext=='md' else 'application/json',headers={'Content-Disposition':f'attachment; filename="personal-{key}-{kind}.{ext}"'})

@router.get('/archive')
def archive_status(): return archive().status()

class ArchiveOption(Strict):
    enabled:bool

@router.post('/archive/configure')
def configure(body:ArchiveOption): return archive().configure(body.enabled)

@router.post('/archive/sync')
def sync(): return bounded(archive().sync)

def stage(raw,options):
    ledger=Ledger()
    h=ledger.file(raw)
    return ledger.preview(h,options=options)

@router.post('/archive/{attempt}/preview')
def stage_archive(attempt:int): return stage(archive().import_csv(attempt),{'source':'Groww current-day archive','archive_attempt':attempt})

class History(Strict):
    symbol:str=Field(min_length=1,max_length=100)
    instrument:str=Field(default='',max_length=300)
    start:date
    end:date

@router.post('/prices/{provider}')
def provider_history(provider:Literal['amfi','groww'],body:History):
    if body.end<body.start or (body.end-body.start).days>366: raise ValueError('Choose an ordered range of at most one year')
    if provider=='amfi':
        from .amfi import historical_csv
        raw=bounded(historical_csv,body.symbol,body.start.isoformat(),body.end.isoformat(),body.instrument or None)
    else:
        frame,_=bounded(GrowwClient().history,body.symbol,body.start,body.end)
        if not body.instrument: raise ValueError('Supply the exact ledger identifier for the NSE symbol')
        out=io.StringIO()
        w=csv.writer(out)
        w.writerow(['kind','date','instrument','price','convention','status'])
        for r in frame.itertuples(): w.writerow(['mark',r.date,body.instrument,r.close,'raw','Groww daily close; verify corporate-action basis'])
        raw=out.getvalue().encode()
    return stage(raw,dict(source=provider,start=str(body.start),end=str(body.end)))
