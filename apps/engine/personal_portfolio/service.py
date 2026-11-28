"""Research projections use one immutable read of the confirmed private ledger."""
import json
import platform
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from .account import active_records, availability, economic, history, reconciliation
from .imports import day, number
from .store import confirmed_records,digest,encoded,now

def serial(obj):
    return json.loads(json.dumps(obj,default=lambda n:float(n) if isinstance(n,Decimal) else n.item(),allow_nan=False))

def read_inputs(ledger):
    with ledger.db() as c:
        c.execute('BEGIN')
        records=confirmed_records(c)
        batches=[dict(r) for r in c.execute('SELECT id,hash,config,confirmed FROM batches WHERE confirmed IS NOT NULL ORDER BY confirmed,id')]
        issues=[dict(r) for r in c.execute("""WITH reviews AS (
            SELECT outcome,ROW_NUMBER() OVER (PARTITION BY hash,json_extract(config,'$.sheet'),num ORDER BY confirmed DESC,batches.rowid DESC) AS latest
            FROM rows JOIN batches ON batches.id=rows.batch WHERE confirmed IS NOT NULL)
            SELECT outcome,COUNT(*) AS count FROM reviews WHERE latest=1 AND outcome IN ('rejected','deferred') GROUP BY outcome""")]
        # The last posting of each business day supplies a cash control, including days with review-only vouchers.
        for b in batches:
            cfg=json.loads(b['config'])
            if cfg['profile']!='groww_balance': continue
            from .imports import inspect
            raw=c.execute('SELECT bytes FROM files WHERE hash=?',(b['hash'],)).fetchone()[0]
            meta,rows=inspect(raw,cfg['sheet'],cfg['header'])
            controls=defaultdict(list)
            for n,row in enumerate(rows,cfg['header']+1):
                data=dict(zip(meta['columns'],row))
                try:
                    dt=day(data[cfg['mapping']['date']])
                    balance=number(data[cfg['mapping']['balance']])
                    change=number(data.get(cfg['mapping'].get('credit'),'') or '0')-number(data.get(cfg['mapping'].get('debit'),'') or '0')
                except (KeyError,ValueError): continue
                controls[dt].append((n,balance,change))
            for dt,values in controls.items():
                # Check the entire debit/credit chain before choosing the last posting.
                forward=all(b[1]-a[1]==b[2] for a,b in zip(values,values[1:]))
                reverse=all(a[1]-b[1]==a[2] for a,b in zip(values,values[1:]))
                if not forward and not reverse or (forward and reverse and values[0][1]!=values[-1][1]):
                    issues.append({'outcome':'unresolved closing cash sequence','date':dt,'count':len(values)})
                    continue
                n,balance,_=values[-1] if forward else values[0]
                records.append(dict(kind='cash_snapshot',date=dt,account=cfg['options'].get('account','Groww'),amount=str(balance),
                                    id=f"{b['id']}:{n}",batch=b['id'],source_row=n))
        from .reconstruction import latest
        from .market_history import records as market_records
        reconstruction=latest(c)
        if reconstruction:
            records.extend(reconstruction.pop('records'))
            records.extend(market_records(ledger.root))
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='broker_observations'").fetchone():
                reconstruction['observations']=[json.loads(r[0]) for r in c.execute('SELECT body FROM broker_observations ORDER BY id')]
        return dict(records=records,batches=batches,review=issues,reconstruction=reconstruction)

def _eligible(dates):
    if not dates: return []
    from .sync import _eligible as is_session
    start,end=map(date.fromisoformat,(min(dates),max(dates)))
    if start.year!=2026 or end.year!=2026: return None
    return [d.isoformat() for i in range((end-start).days+1) if is_session(d:=start+timedelta(days=i))]

def research_inputs(rs,timeline):
    prices=defaultdict(dict)
    weights={}
    breaks=defaultdict(list)
    for r in rs:
        if r['kind'] in ('return_level','dividend','split','bonus') and r.get('instrument'):
            breaks[r['instrument']].append(availability(r))
    switching={i:min(days) for i,days in breaks.items()}
    first_level={}
    for r in rs:
        if r['kind']=='return_level':
            i=r['instrument']
            first_level[i]=min(first_level.get(i,r['date']),r['date'])
    for r in rs:
        if r['kind'] not in ('mark','return_level'): continue
        if r['kind']=='mark' and r['date']>=switching.get(r['instrument'],'9999-12-31'): continue
        # A missing boundary observation prevents linking raw and rebased level histories.
        if r['kind']=='return_level' and r['date']==first_level[r['instrument']] and any(
            x['kind']=='mark' and x['instrument']==r['instrument'] and x['date']<r['date'] for x in rs): continue
        if (r.get('wrapper')=='fund' or r.get('convention')=='nav') and not r.get('published'): continue
        published=r.get('published','')
        # Cash equity decision cutoff. Delayed NAV publication cannot enter that close's forecast.
        if published and (published[:10]>r['date'] or (published[:10]==r['date'] and published[11:16]>'15:30')): continue
        prices[r['date']][r['instrument']]=float(r['price'])
    for dt,s in timeline.items():
        if s['nav'] is None or s['nav']<=0 or s['stale'] or s['issues']: continue
        if any((h.get('published') and h['published'][:16]>dt+'T15:30') or (h['wrapper']=='fund' and not h.get('published')) for h in s['holdings']):continue
        w=defaultdict(float)
        for h in s['holdings']: w[h['instrument']]+=float(h['weight'])
        weights[dt]=dict(w)
    return prices,weights

def execution_inputs(records,decision,snapshot,provided):
    """Size at decision close. Only the next session's fill marks may come from beyond it."""
    if snapshot['nav'] is None or snapshot['cash'] is None:return None
    declared=sorted({r['date'] for r in records if r['kind']=='session' and r['date']>decision})
    d=date.fromisoformat(decision)
    if d.year==2026:
        from .sync import _eligible
        for i in range(1,16):
            nxt=d+timedelta(days=i)
            if nxt.year!=d.year:break
            if _eligible(nxt):
                declared=[nxt.isoformat()]
                break
    if not declared:
        declared=sorted(day(s) for s in (provided or {}).get('sessions',[]) if day(s)>decision)
    if not declared:return None
    nxt=declared[0]
    decision_prices={h['instrument']:float(h['price']) for h in snapshot['holdings'] if h['mark_date']==decision and h['price'] is not None}
    execution_prices={r['instrument']:float(r['price']) for r in active_records(records,nxt) if r['date']==nxt and r['kind']=='mark'}
    if provided:
        execution_prices={**provided.get('execution_prices',{}).get(nxt,{}),**execution_prices}
    cash=max(0.,float(snapshot['cash']+min(0,snapshot['unsettled'])))
    if provided and provided.get('settled_cash') is not None:cash=min(cash,float(provided['settled_cash']))
    return dict(sessions=[nxt],decision_prices=decision_prices,execution_prices={nxt:execution_prices},settled_cash=cash)

def strategy_attribution(timeline,records):
    """Daily actual P&L attributed to the tag assigned before the session opened."""
    tags=[r for r in records if r['kind']=='tag']
    definitions={(r['account'],r['tag'],r['reference']):r for r in records if r['kind']=='strategy_definition'}
    def first_eligible(r):
        boundary=max(r['date'],availability(r))
        if not r.get('frozen'):return boundary
        definition=definitions.get((r['account'],r['tag'],r.get('reference')))
        if not definition:return '9999-12-31'
        return max(boundary,r['frozen'],r.get('recorded','')[:10],definition['date'],definition.get('recorded','')[:10])
    by_day=defaultdict(list)
    for r in economic(records)[0]: by_day[r['date']].append(r)
    prev={}
    rows=[]
    for dt,s in timeline.items():
        end=defaultdict(float)
        invalid=set()
        for h in s['holdings']:
            key=(h['account'],h['instrument'],h['folio'])
            if h['value'] is None or h['mark_date']!=dt: invalid.add(key)
            else: end[key]+=float(h['value'])
        groups=defaultdict(lambda:dict(start=0.,end=0.,purchases=0.,sales=0.,income=0.,costs=0.,complete=True))
        def group(key):
            account,i,folio=key
            eligible=[r for r in tags if r['account']==account and r['instrument']==i and
                      (not r.get('folio') or r['folio']==folio) and first_eligible(r)<dt]
            if not eligible: return groups['Unassigned']
            tag=max(eligible,key=lambda r:(r['date'],r.get('recorded','')))
            return groups[tag['tag']+(' · frozen actual' if tag.get('frozen') else ' · discretionary actual')]
        for i in sorted(prev.keys()|end.keys()|invalid):
            g=group(i)
            g['start']+=prev.get(i) or 0.
            g['end']+=end.get(i,0.)
            if i in invalid or (i in prev and prev[i] is None): g['complete']=False
        for r in by_day[dt]:
            k=r.get('side',r['kind'])
            if k not in ('buy','sell','dividend','interest','coupon','fee','tax','opening','maturity','reversal','transfer_in','transfer_out'): continue
            g=group((r['account'],r.get('instrument'),r.get('folio','')))
            amt=float(r.get('amount',Decimal(r.get('quantity','0'))*Decimal(r.get('price','0'))))
            if k in ('buy','sell'): g['purchases' if k=='buy' else 'sales']+=amt
            elif k in ('dividend','interest','coupon'): g['income']+=amt
            elif k in ('fee','tax'): g['costs']+=amt
            else: g['complete']=False
            g['costs']+=float(r.get('fees',0))+float(r.get('taxes',0))
        for label,g in groups.items():
            capital=g['start']+g['purchases']
            pnl=g['end']-g['start']-g['purchases']+g['sales']+g['income']-g['costs'] if g['complete'] else None
            rows.append(dict(date=dt,tag=label,capital=capital,pnl=pnl,**{'return':pnl/capital if capital>0 and pnl is not None else None}))
        prev={**end,**dict.fromkeys(invalid)}
    return dict(method='Actual invested sleeves. Prior closing marked capital plus gross same-day purchases funds each daily return. Sales release capital at close. Unassigned includes account-level income and fees. Frozen attribution starts after recorded assignment.',rows=rows)

def analyze(inputs,params):
    # Initialize both numerical backends before imposing the same BLAS reduction
    # order in the gateway worker, tests and standalone manifest replay.
    from . import performance,risk
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=1,user_api='blas'):
        return _analyze(inputs,params)

def _analyze(inputs,params):
    from .performance import analyze_performance,policy_levels,equity_sleeve
    from .risk import analyze_risk, allocation_history
    from .study import forecast_study
    records=inputs['records']
    dates=[r['date'] for r in records if r.get('date')]
    end=params.get('as_of') or max(dates,default=date.today().isoformat())
    day(end)
    if not dates or end<min(dates):
        return dict(as_of=end,empty=True,review=inputs['review'],holdings=[],dates=sorted(set(dates)),checks=[])
    rs=active_records(records,end)
    timeline=history(records,end)
    checks=reconciliation(rs,timeline)
    from .coverage import apply_coverage
    reconstruction=inputs.get('reconstruction',{})
    chart=apply_coverage(timeline,rs,reconstruction)
    snap=timeline[end]
    blend=params.get('policy_blend') or {}
    benchmark_levels=policy_levels(rs,blend)
    restated=history(rs,end) if any(r['kind']=='reversal' and r['date']<=end for r in records) else timeline
    perf=analyze_performance(restated,rs+benchmark_levels,benchmark='Policy blend' if blend else params.get('benchmark','NIFTY 50 TRI'),risk_free=params.get('risk_free',0),downside_target=params.get('downside_target',0))
    perf['conventions']['corrections']='Performance uses the corrected economic history available at the report date. Previously saved reports preserve their original inputs.'
    if blend:
        perf['benchmark'].update(weights=blend,rebalance='Daily fixed weights at the previous close. The series stops at an incomplete component date.',components={r['instrument']:r['convention'] for r in rs if r['kind']=='benchmark' and r['instrument'] in blend})
    equity=equity_sleeve(restated,rs,params.get('equity_benchmark','NIFTY 50 TRI'),params.get('risk_free',0),params.get('downside_target',0))
    prices,weights=research_inputs(rs,timeline)
    sessions=sorted({r['date'] for r in rs if r['kind']=='session'}) or _eligible(prices.keys())
    research_panel={d:prices.get(d,{}) for d in (sessions if sessions is not None else sorted(prices))}
    factors=defaultdict(dict)
    for r in rs:
        if r['kind']=='factor' and availability(r)<=r['date']: factors[r['date']][r['instrument']]=float(r['amount'])
    options=dict(params.get('risk_options',{}))
    options.update(risk_free_rate=params.get('risk_free',0),downside_target=params.get('downside_target',0))
    execution=execution_inputs(records,end,snap,options.pop('execution',None))
    if execution:options['execution']=execution
    returns={p['date']:p['daily_return'] for p in perf['series'] if p['daily_return'] is not None}
    last=None
    actual_pnl={}
    for d,s in restated.items():
        if d in returns and last and last['nav'] is not None and s['nav'] is not None: actual_pnl[d]=float(s['nav']-last['nav']-s['flow'])
        last=s
    options['actual_pnl']=actual_pnl
    classes=[r for r in rs if r['kind']=='classification']
    disclosures=[r for r in rs if r['kind']=='disclosure']
    quality=[]
    if inputs['review']: quality.append('Confirmed batches contain deferred or rejected rows. Reconstructed amounts and returns cover accepted records only.')
    if any(r['kind'] in ('buy','sell','executed_order') and not r.get('settlement') for r in rs):
        quality.append('Missing posting dates use trade-date cash. Compare unsettled balances with contract notes.')
    if any(r['kind']=='executed_order' for r in rs): quality.append('Executed order summaries can omit contract-note fees and individual fills.')
    if any(r['kind']=='mark' and not r.get('published') for r in rs): quality.append('Undated publication times assume marks were known at the supplied business close.')
    if not sessions: quality.append('Outside verified NSE calendar coverage, risk intervals follow supplied mark dates. Import a complete session grid for exchange-session forecasts.')
    if any('instrument' not in r for r in rs if r['kind']=='dividend'): quality.append('Unassigned dividends require security-level total-return histories for distribution-adjusted risk.')
    if any(r['kind'] in ('split','bonus','dividend') and r.get('instrument') for r in rs): quality.append('Securities with distributions or corporate actions require separate return_level inputs for risk estimation.')
    positions=snap['holdings']
    try:
        risk=analyze_risk(end,positions,research_panel,snap['nav'],classifications=classes,disclosures=disclosures,actual_returns=returns,factors=factors,options=options)
        allocations=allocation_history([dict(date=d,positions=s['holdings'],nav=s['nav']) for d,s in timeline.items()],classes,disclosures)
    except ValueError as e:
        risk={k:{'status':'unavailable','reason':str(e)} for k in ('risk','allocation','actual','stress','construction','factors','regimes')}
        allocations=[]
    contrib=risk['risk'].get('sample',{}).get('contributions',{})
    risk.pop('as_of',None)
    for h in positions:
        total=sum((other['units'] for other in positions if other['instrument']==h['instrument']),Decimal(0))
        share=contrib.get(h['instrument'],{}).get('share')
        h['risk_share']=share*float(h['units']/total) if share is not None and total else None
    study=forecast_study(prices,weights,lookback=params.get('lookback',60),sessions=sessions,start=params.get('study_start'),end=end)
    totals=defaultdict(Decimal)
    for r in rs:
        if r['kind']=='holding' and 'amount' in r:
            totals[(r['date'],r['account'],r.get('coverage',r.get('wrapper','unspecified')),r.get('batch',''))]+=Decimal(r['amount'])
    observed=defaultdict(dict)
    for (dt,a,scope,batch),total in totals.items():observed[dt][a+' · '+scope+' · '+batch[:8]]=total
    audit={k:[r for r in reconstruction.get(k,[]) if r.get('date','')<=end] for k in ('controls','exceptions','observations','postings')}
    counterfactual={}
    if params.get('counterfactual_start'):
        from .counterfactual import compare
        counterfactual['counterfactual']=compare(timeline, records, sessions, checks, params['counterfactual_start'], end)
    return serial(dict(empty=False,as_of=end,dates=sorted(set(dates)),overview=snap,holdings=positions,quality=quality+snap['issues'],observed_holdings=observed,
                       reconstruction=audit,history=chart,
                       performance=perf,equity_performance=equity,checks=checks,review=inputs['review'],**risk,**counterfactual,allocation_history=allocations,study=study,
                       strategies=strategy_attribution(timeline,rs),research_basis='Retrospective reconstruction from confirmed private evidence'))

def identity():
    root=Path(__file__).resolve().parent
    code={p.name:digest(p.read_bytes()) for p in sorted(root.glob('*.py'))}
    for name in ['qresearch/risk_simulation.py','portfolio/allocation.py','india/calendar.py','qresearch/modeling.py','qresearch/allocation_study.py']:
        code[name]=digest((root.parent/name).read_bytes())
    return dict(code=code,python=platform.python_version(),blas_threads=1,dependencies={p:version(p) for p in ('numpy','scipy','pandas','lxml','scikit-learn','threadpoolctl')})

def markdown(report,stamp):
    lines=['# Private personal portfolio report','',f"Reconstructed through {report['as_of']} · saved {stamp}",'']
    def cell(v):
        if v is None: return 'Unavailable'
        if isinstance(v,float): return format(v,'.9g')
        return str(v).replace('|','&#124;').replace('\n',' ')
    def table(title,headers,rows):
        lines.extend(['## '+title,'','| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |'])
        for row in rows: lines.append('| '+' | '.join(cell(v) for v in row)+' |')
        lines.append('')
    def section(title,body):
        lines.extend(['## '+title,''])
        def entry(k,v,depth=0):
            if isinstance(v,(dict,list)):
                lines.append('  '*depth+'- **'+cell(k)+'**')
                for name,value in (v.items() if isinstance(v,dict) else enumerate(v,1)): entry(name,value,depth+1)
            else: lines.append('  '*depth+'- '+cell(k).replace('_',' ')+' — '+cell(v))
        for k,v in body.items(): entry(k,v)
        lines.append('')
    overview=report['overview']
    table('Closing account',['Measure','INR'],[(k,overview[k]) for k in ('nav','contributions','pnl','cash','unsettled','invested','income','costs')])
    table('Holdings',['Instrument','Folio','Units','Mark date','Marked INR','FIFO P&L INR'],[(h['instrument'],h['folio'],h['units'],h['mark_date'],h['value'],h['pnl']) for h in report['holdings']])
    table('Statement reconciliation',['Date','Account','Instrument','Measure','Reconstructed','Observed','Difference','Tolerance','Outcome','Timing'],[[c[k] for k in ('date','account','instrument','measure','expected','observed','difference','tolerance','status','cause')] for c in report['checks']])
    perf=report['performance']
    table('Performance',['Measure','Value','From','Through','Observations','Reason if unavailable'],[(k,v,*[perf['details'][k][f] for f in ('start','end','observations','reason')]) for k,v in perf['metrics'].items()])
    section('Timing and benchmark conventions',dict(**perf['conventions'],benchmark=perf['benchmark']))
    section('Equity sleeve comparison',{k:report['equity_performance'][k] for k in ('metrics','benchmark','conventions')})
    table('Dated wealth and normalised indices',['Date','External flow INR','Account INR','Benchmark INR','Portfolio index','Benchmark index'],[[r[k] for k in ('date','flow','portfolio_wealth','benchmark_wealth','portfolio_index','benchmark_index')] for r in perf['series']])
    for title,key in [('Allocation and exposures','allocation'),('Risk attribution','risk'),('Actual historical losses','actual'),('Stress tests','stress'),('Portfolio construction','construction'),('Factors','factors'),('Regimes','regimes'),('Strategy attribution','strategies')]:
        section(title,report[key])
    section('Paired next-session forecast losses',{k:report['study'][k] for k in ('summary','protocol','exclusion_counts')})
    if 'counterfactual' in report:
        comparison=report['counterfactual']
        section('Cash-flow-matched allocation comparison',{k:v for k,v in comparison.items() if k not in ('series','trades','refits')})
        if comparison['status']=='available':
            fields=['date','actual','passive','optimized','tail_constrained','regime_aware']
            table('Session closing wealth in INR',fields,[[row[k] for k in fields] for row in comparison['series']])
    section('Evidence coverage',dict(limitations=report['quality'],review=report['review']))
    section('Reconstruction evidence',dict(earliest_supported=report['history']['earliest'],**report['reconstruction']))
    return '\n'.join(lines)

def save_report(ledger,params):
    inputs=read_inputs(ledger)
    report=analyze(inputs,params)
    if report['empty']: raise ValueError('Confirm account records before exporting a research report')
    stamp=now()
    key=uuid4().hex
    manifest=dict(version=1,id=key,created=stamp,parameters=params,identity=identity(),seeds=[],input_snapshots=inputs,
                  conventions=report['performance']['conventions'],study_protocol=report['study']['protocol'],result_sha256=digest(encoded(report).encode()))
    body=encoded(report)
    with ledger.db(True) as c: c.execute('INSERT INTO reports VALUES(?,?,?,?,?)',(key,stamp,body,encoded(manifest),markdown(report,stamp)))
    return dict(id=key,created=stamp,as_of=report['as_of'])

def reproduce(manifest):
    if manifest['version']!=1 or identity()!=manifest['identity']: raise ValueError('Code or dependency identity differs from the saved manifest')
    result=analyze(manifest['input_snapshots'],manifest['parameters'])
    if digest(encoded(result).encode())!=manifest['result_sha256']: raise ValueError('Replayed research differs from the frozen result')
    return result
