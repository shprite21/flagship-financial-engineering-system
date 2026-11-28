"""Dated reconstruction and independent broker observations for the terminal."""
from collections import defaultdict
from decimal import Decimal
from .account import val, ZERO

def wrapper(row):
    if row['wrapper']=='listed':
        return 'etf' if row['instrument'].startswith('INF') else 'stock'
    return row['wrapper']


def apply_coverage(timeline, records, reconstruction):
    strict=bool(reconstruction)
    statements=defaultdict(list);activities=defaultdict(list)
    for r in records:
        if r['kind']=='holding':statements[r['date'],r.get('coverage')].append(r)
        if r['kind'] in ('buy','sell','executed_order','opening','transfer_in','transfer_out','split','bonus','reorganisation'):
            activities[r['date']].append(r)
    first_cash=min((r['date'] for r in records if r['kind']=='opening_cash'),default=None)
    first={}; output=[]; names={}; trails=defaultdict(list);basis_anchors={}
    basis_dates=defaultdict(list)
    for c in reconstruction.get('controls',[]):
        if c['label']=='Open acquisition basis':basis_dates[c['date']].append(c)
    exceptions=defaultdict(list)
    for r in reconstruction.get('exceptions',[]):
        exceptions[r['date']].append(r['reason'])
    for dt,s in timeline.items():
        reasons=[]
        for h in s['holdings']:
            h['wrapper']=wrapper(h)
        if strict:
            # Independent checks have already run on the untouched transaction replay.
            # Anchor only the complete wrapper statement on its actual observation date.
            for scope in ('listed','fund'):
                rows=statements.get((dt,scope),[])
                if not rows:continue
                kinds=('stock','etf') if scope=='listed' else ('fund',)
                accounts={r['account'] for r in rows}
                measured=[h for h in s['holdings'] if h['wrapper'] not in kinds or h['account'] not in accounts]
                for r in rows:
                    q=val(r,'quantity')
                    if q<=0 or 'amount' not in r:continue
                    value=val(r,'amount');basis=val(r,'basis') if 'basis' in r else None
                    measured.append(dict(instrument=r['instrument'],name=r.get('name',r['instrument']),account=r['account'],
                        folio=r.get('folio',''),wrapper=wrapper(r),units=q,basis=basis,average_cost=basis/q if basis is not None else None,
                        price=value/q,mark_date=dt,mark_status='Dated broker statement',value=value,pnl=value-basis if basis is not None else None,
                        weight=None,published=None))
                s['holdings']=measured
            for r in activities[dt]:
                basis_anchors.pop((r['account'],r.get('instrument')),None)
            for c in basis_dates[dt]:
                basis_anchors['Groww',c['instrument']]=c
            for h in s['holdings']:
                anchor=basis_anchors.get((h['account'],h['instrument']))
                if anchor and h['units']==Decimal(anchor['units']):
                    h['basis']=Decimal(anchor['value'])
                    h['pnl']=h['value']-h['basis'] if h['value'] is not None else None
        values=defaultdict(lambda:ZERO); valid=defaultdict(lambda:True)
        for h in s['holdings']:
            i=h['instrument'];w=h['wrapper'];names[i]=h['name']
            if h['units']<0:
                reasons.append(h['name']+' · missing acquisition ('+str(-h['units'])+' units)')
                valid[w]=False
            if h['mark_date']!=dt or h['value'] is None:
                reasons.append(h['name']+' · '+('no mark' if not h['mark_date'] else 'last mark '+h['mark_date']))
                valid[w]=False
            if h['value'] is not None:values[w]+=h['value']
            trails[i].append(dict(date=dt,units=float(h['units']),cost=float(h['basis']) if h['basis'] is not None else None,
                                  mark=float(h['price']) if h['price'] is not None and h['mark_date']==dt else None))
        for r in activities[dt]:
            i=r.get('instrument')
            if i:
                if not trails[i] or trails[i][-1]['date']!=dt:trails[i].append(dict(date=dt,units=0,cost=0,mark=None))
                trails[i][-1].setdefault('activity',[]).append(dict(kind=r.get('side',r['kind']),quantity=r.get('quantity'),row=r.get('source_row')))
                names.setdefault(i,r.get('name',i))
        groups={w:float(values[w]) if valid[w] else None for w in ('stock','etf','fund')}
        for w,v in groups.items():
            if v is not None and v>0:first.setdefault(w,dt)
        if all(groups[w] is not None for w in ('stock','etf')) and (groups['stock'] or groups['etf']):first.setdefault('listed',dt)
        if strict:
            if first_cash is None or dt<first_cash:reasons.append('Opening broker cash unavailable')
            if any('bill match' in x or 'unique gross' in x for x in exceptions[dt]):reasons.append('Settlement cash not fully identified')
            s['nav']=None if reasons or s['cash'] is None else s['cash']+s['unsettled']+sum(values.values(),ZERO)
            s['invested']=sum((h['basis'] for h in s['holdings']),ZERO) if all(h['basis'] is not None and h['units']>=0 for h in s['holdings']) else None
            s['unrealised']=sum((h['pnl'] for h in s['holdings']),ZERO) if s['nav'] is not None and all(h['pnl'] is not None for h in s['holdings']) else None
            s['covered']=sum(h['mark_date']==dt for h in s['holdings'])
            s['mark_count']=len(s['holdings']);s['stale']=sum(h['mark_date'] not in ('',None,dt) for h in s['holdings'])
            for h in s['holdings']:h['weight']=h['value']/s['nav'] if h['value'] is not None and s['nav'] else None
            if reasons:s['pnl']=None
        if s['nav'] is not None and s['nav']>0:first.setdefault('whole_account',dt)
        output.append(dict(date=dt,nav=s['nav'],invested=s['invested'],contributions=s['contributions'],cash=s['cash'],unsettled=s['unsettled'],
                           **groups,coverage='Incomplete' if reasons else 'Reported or reconstructed',reasons=reasons))
    return dict(series=output,earliest=first,instruments=names,timelines=dict(trails))
