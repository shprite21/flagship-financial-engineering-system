import assert from 'node:assert/strict';
import {test} from 'node:test';
import {forecastExport,parseForecast} from '../lib/monument-forecast.ts';

function frozen(){
  const start=Date.parse('2026-12-14T05:05:00Z');
  const when=(minute,offset=0)=>new Date(start+minute*60000+offset).toISOString();
  const history=Array.from({length:21},(_,i)=>({end:when(i+1),event:when(i+1,-15000),
    received:when(i+1,-14960),spot:100+i}));
  const frame={id:'a'.repeat(64),minute:21,cutoff:when(21),model:{start:when(0)},
    minutes:history.map(c=>({spot:{last_event:c.event,received:c.received,last:c.spot}}))};
  const current=[5,15,30,60].map((horizon,i)=>({id:String(i+1).repeat(64),inputs:'f'.repeat(64),
    origin:21,issued:when(21),horizon,due:when(21+horizon),available:21,reason:null,
    estimates:['rolling','ewma','drift'].map(model=>({model,mean_log:-.005,mean_return:0,mean_abs_log:.08,
      mean_price:120,variance:.01,sigma:.1,quantiles:[100,119,140],probabilities:[.45,.1,.45]}))}));
  const data={version:1,classification:'synthetic-replay',execution:'disabled',signal:'NO SIGNAL',
    source:'b'.repeat(64),id:'c'.repeat(64),book:'c'.repeat(64),request:{tape:frame.id,minute:21,gap:false},
    as_of:frame.cutoff,band:.0005,decay:.94,window:20,current,history,review:null};
  return {frame,data,when};
}

function review(){
  const {data,frame,when}=frozen();
  const models=['rolling','ewma','drift'];
  const subsequent=Array.from({length:5},(_,i)=>({end:when(i+22),event:when(i+22,-15000),
    received:when(i+22,-14960),spot:121+i}));
  data.id='e'.repeat(64);
  data.review={book:data.book,advance:5,through:when(26),subsequent,
    matches:[{forecast:data.current[0].id,origin:21,horizon:5,due:when(26),price:125,actual_log:.04,
      realized_variance:.01,direction:'up',
      losses:models.map(model=>({model,brier:.4,qlike:-1,error_log:.045,covered:true}))}],
    summary:[5,15,30,60].flatMap(horizon=>models.map(model=>({
      model,horizon,eligible:1,bias_last_five:null,unmatched:0,
      ...(horizon===5?{scored:1,pending:0,brier:.4,qlike:-1,mae_log:.045,coverage:1,
        forecast_share:[.45,.1,.45],actual_share:[0,0,1]}:{scored:0,pending:1,brier:null,qlike:null,
        mae_log:null,coverage:null,forecast_share:null,actual_share:null}),
    })))};
  return {frame,data};
}

test('forecast and review bind to the exact chart, request and stored book',()=>{
  const {frame,data}=frozen();
  assert.deepEqual(parseForecast(data,frame,{gap:false}),data);
  assert.deepEqual(parseForecast(data,frame,{id:data.id}),data);
  assert.throws(()=>parseForecast(data,frame,{gap:true}));
  assert.throws(()=>parseForecast(data,frame,{id:frame.id}));
  assert.throws(()=>forecastExport('../orders'));
  const scored=review().data;
  assert.deepEqual(parseForecast(scored,frame,{advance:5,book:data.id}),scored);
  assert.throws(()=>parseForecast(scored,frame,{advance:15,book:data.id}));
  assert.throws(()=>parseForecast(scored,frame,{gap:false}));
});

test('reject future data, unreliable probabilities and mixed model or clock versions',()=>{
  for(const mutate of [
    d=>{d.execution='live';},d=>{d.signal='BUY';},d=>{d.history[14].spot=199;},
    d=>{d.current[0].estimates[0].probabilities=[.3,.4,.4];},
    d=>{d.current[1].estimates[1].quantiles=[100,90,102];},d=>{d.current[3].due=d.as_of;},
    d=>{d.current[2].id=d.current[1].id;},d=>{d.current[0].available=20;},
    d=>{d.history[0].received=d.as_of;},d=>{d.current[3].inputs=d.book;},
    d=>{d.history.push(d.history[20]);},d=>{d.current[1].estimates[2].model='rolling';},
  ]){
    const {frame,data}=frozen();
    mutate(data);
    assert.throws(()=>parseForecast(data,frame,{gap:false}));
  }
});

test('missing, duplicated or immature labels cannot enter a review',()=>{
  for(const mutate of [
    r=>{r.matches.push(r.matches[0]);},r=>{r.matches[0].origin=22;},r=>{r.matches[0].price=124;},
    r=>{r.summary[3].brier=0;},r=>{r.matches[0].forecast=r.book;},r=>{r.summary[0].scored=0;},
    r=>{r.subsequent[4].spot=null;},r=>{r.subsequent.pop();},r=>{r.through=r.subsequent[3].end;},
  ]){
    const {frame,data}=review();
    mutate(data.review);
    assert.throws(()=>parseForecast(data,frame,{id:data.id}));
  }
});
