"""Independently replay exported paper journals for scheduled research reviews."""
import json
from .storage import digest,apply_changes
from .models import utc,Feed


def review_export(record):
    previous='';state={};seen=set();sessions={};processed=set()
    config=record['config'];created=utc(config['created_at'])
    for key,value in record.get('inputs',{}).items():
        if digest(value)!=key:raise ValueError('Changed frozen paper input')
    for event in record['events']:
        if event['key'] in seen:raise ValueError('Duplicate paper event key')
        seen.add(event['key'])
        if event['previous']!=previous or event['hash']!=digest(dict(previous=previous,key=event['key'],body=event['body'])):
            raise ValueError('Changed paper event chain')
        body=event['body'];at=utc(body['recorded_at'])
        if at<created:raise ValueError('Event predates registration')
        if body['kind']=='registration' and body['detail'].get('config_hash')!=digest(config):
            raise ValueError('Changed frozen strategy')
        detail=body['detail'];input_key=detail.get('input_hash')
        if input_key:
            if input_key not in record['inputs']:raise ValueError('Missing frozen feed input')
            feed=record['inputs'][input_key]
            Feed.model_validate(feed)
            for session in feed.get('sessions',[]):
                sessions[utc(session['close'])]=session['date']
        if body['kind']=='bar_and_decision':
            market=utc(detail['market_at']);received=utc(detail['provider_received_at'])
            if not created<=market<=received<=at:raise ValueError('Non-prospective market/receipt chronology')
            if not input_key:raise ValueError('Missing market input receipt')
            bars=[b for b in feed['bars'] if utc(b['end'])==market and b['symbol'] in config['spec']['universe']]
            if {b['symbol'] for b in bars}!=set(config['spec']['universe']):raise ValueError('Incomplete market input')
            if any(utc(b['received_at'])>at for b in bars):raise ValueError('Future market receipt')
            processed.add(market)
        apply_changes(state,json.loads(json.dumps(body['changes'])))
        previous=event['hash']
    if state!=record['state']:raise ValueError('Paper checkpoint does not replay')
    if not record['events'] or record['events'][0]['body']['kind']!='registration':
        raise ValueError('Missing registration event')
    observations={}
    for row in state.get('nav_history',[]):
        date=utc(row['date'])
        if date<created:raise ValueError('Historical valuation cannot count as forward observation')
        if date not in processed:raise ValueError('Valuation has no matching processed market event')
        if date in sessions:
            observations[sessions[date]]=row
    ordered=[observations[k] for k in sorted(observations)]
    reviews=[]
    initial=sum(a['initial'] for a in state['accounts'].values())
    for horizon in [30,60,90]:
        ready=len(ordered)>=horizon
        selected=ordered[:horizon] if ready else []
        nav=[initial]+[r['value'] for r in selected]
        peak=initial;drawdown=0.
        for value in nav:
            peak=max(peak,value);drawdown=min(drawdown,value/peak-1)
        reviews.append(dict(trading_sessions=horizon,status='available' if ready else 'awaiting observations',
            observed_sessions=len(ordered),missing_sessions=max(0,horizon-len(ordered)),
            total_return=nav[-1]/initial-1 if ready else None,max_drawdown=drawdown if ready else None,
            first=selected[0]['date'] if ready else None,last=selected[-1]['date'] if ready else None))
    return dict(schema=1,deployment_id=record['id'],event_count=len(record['events']),
        frozen_config_hash=digest(config),terminal_event_hash=previous,replay_verified=True,
        execution_kind='FES simulated paper accounting; vendor/synthetic provenance is retained in inputs',
        broker_confirmed=False,live_execution=False,status=state['status'],reviews=reviews,
        limitation='Only valuations at declared exchange session closes count. A passed report does not authorize activation or establish independent broker fills.')
