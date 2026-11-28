"""Private portfolio adapters for the four canonical Q research engines."""
from collections import defaultdict
from .account import active_records, history
from .coverage import apply_coverage
from .service import read_inputs, serial
from evidence.storage import Store
from qresearch.history import package, validate_history

ACTIONS={'risk':'multi-asset-risk','regime':'hmm-multi-strategy','pairs':'basket-walk-forward','pricing':'options-pricing','dealer':'options-simulation'}


def registry(ledger):return Store(ledger.root/'workbenches')


def run(ledger,module,dt,selection,assumptions):
    from qresearch.service import ACTIONS as engines, run as compute
    inputs=read_inputs(ledger)
    rs=active_records(inputs['records'],dt)
    if not rs:raise ValueError('No confirmed account records on this date')
    timeline=history(rs,dt)
    apply_coverage(timeline,rs,inputs.get('reconstruction',{}))
    s=timeline[dt]
    current=defaultdict(list)
    for h in s['holdings']:
        if h['units']>0:current[h['instrument']].append(h)
    ids=selection or sorted(current)
    if len(set(ids))!=len(ids) or any(i not in current for i in ids):raise ValueError('Select distinct holdings owned on the snapshot date')
    if not 1<=len(ids)<=12:raise ValueError('Select between one and twelve dated holdings')
    if module in ('pricing','dealer') and len(ids)!=1:raise ValueError('Select one listed underlying')
    if module in ('pairs','regime') and len(ids)<2:raise ValueError('Select at least two instruments for this study')
    selected=[h for i in ids for h in current[i]]
    if module in ('pricing','dealer','risk') and any(h['mark_date']!=dt or h['value'] is None for h in selected):
        raise ValueError('Selected holdings need a same-date mark')
    db=registry(ledger)
    action=ACTIONS[module];settings={};dataset=None;aliases={}
    if module in ('pricing','dealer'):
        if selected[0]['wrapper'] not in ('listed','stock','etf'):raise ValueError('Select a listed stock or ETF underlying')
        spot=float(selected[0]['price'])
        settings=dict(spot=spot,strike=spot,**{k:v for k,v in assumptions.items() if k!='strike'})
        if 'strike' in assumptions:settings['strike']=assumptions['strike']
    else:
        sessions=sorted({r['date'] for r in rs if r['kind']=='session'})
        panel=defaultdict(dict);sources=set()
        for r in rs:
            known=r.get('published','')
            if module in ('pairs','regime') and r.get('wrapper')=='fund' and not known:continue
            if known and known[:16]>r['date']+'T15:30':continue
            if r['kind']=='return_level' and r['instrument'] in ids:
                panel[r['date']][r['instrument']]=float(r['price'])
                sources.add(r.get('source_hash') or r.get('batch',''))
        sessions=sessions or sorted(panel)
        need={'risk':40,'pairs':140,'regime':170}[module]
        valid=[];missing=''
        for d in reversed(sessions):
            absent=[current[i][0]['name'] for i in ids if i not in panel[d]]
            if absent:
                missing=' Missing on '+d+': '+', '.join(absent)+'.'
                break
            valid.append(d)
            if len(valid)==2000:break
        if not valid or valid[0]!=dt or len(valid)<need:
            raise ValueError(f'{module.title()} needs {need} consecutive common return-adjusted closes ending {dt}. Available: {len(valid)}.'+missing)
        aliases={i:('A'+str(n+1)) for n,i in enumerate(ids)}
        rows=[{'date':d,**{aliases[i]:panel[d][i] for i in ids}} for d in reversed(valid)]
        frame=validate_history(rows,list(aliases.values()))
        source=dict(kind='Private ledger return levels',synthetic=all(i.startswith('SYN-') for i in ids),instruments=aliases,sources=sorted(sources))
        dataset=db.put('quant_dataset',package('Private dated holdings',frame,list(aliases.values()),'INR',source,
            ['Fixed basket selected from actual holdings on the snapshot date. Historical model returns are hypothetical.']))
        settings={'history_id':dataset}
        if module=='risk':
            if s['nav'] is None or s['nav']<=0:raise ValueError('Risk weights require a fully valued account on the selected date')
            if set(ids)!=set(current):raise ValueError('Select every dated holding to simulate whole-account risk with residual cash')
            settings.update(weights={aliases[i]:float(sum(h['value'] for h in current[i])/s['nav']) for i in ids},initial_value=float(s['nav']))
        elif module=='regime':settings.update(initial_train=160)
        else:settings.update(train_window=120,validation_window=40,test_window=20,trials=6)
    snapshot=serial(dict(as_of=dt,currency='INR',holdings=selected,cash=s['cash'],unsettled=s['unsettled'],nav=s['nav'],
                          history_id=dataset,asset_columns=aliases,coverage={'stale':s['stale'],'issues':s['issues']},action=action,parameters=settings))
    snap_id=db.put('portfolio_snapshot',snapshot)
    schema=engines[action][0];config=schema.model_validate(settings)
    result_id=compute(db,action,config,lambda:False,lambda *_:None)
    key=db.put('portfolio_study',dict(snapshot=snap_id,result=result_id,action=action,as_of=dt))
    return result(ledger,key)


def result(ledger,key):
    db=registry(ledger);link=db.get(key,'portfolio_study')
    artifact=db.get(link['result'],'quant_result')
    return dict(id=key,**link,snapshot_data=db.get(link['snapshot'],'portfolio_snapshot'),
                artifact={k:artifact[k] for k in ('name','synthetic','results','charts','limitations','configuration') if k in artifact})
