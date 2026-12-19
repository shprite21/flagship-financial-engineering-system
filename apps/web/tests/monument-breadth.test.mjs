import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseBreadth,breadthExport} from '../lib/monument-breadth.ts';

function fixture(){
  const iso=t=>new Date(Date.UTC(2026,11,14,5)+t).toISOString();
  const anchor={id:'a'.repeat(64),chain:{analysis_ready:true,spot:{value:100.5},cutoff:iso(0)}};
  const prints=Array.from({length:20},(_,i)=>({sequence:i+1,event:iso(-571000+i*30000),
    received:iso(-570960+i*30000),price:i<10?100:100.5,quantity:10}));
  const members=Array.from({length:50},(_,i)=>({symbol:'M'+i,sector:'S'+(i%5),start_price:100,
    float_shares:1000,cash_per_share:0,valid_from:iso(-700000),valid_until:iso(50000),
    known:iso(-600000),prints:structuredClone(prints)}));
  const inputs={index_start:100,index_end:100.5,cutoff:iso(0),members};
  const rows=members.map(m=>({symbol:m.symbol,sector:m.sector,source:'b'.repeat(64),
    weight:.02,start:100,cash:0,last:100.5,change:.005,contribution:.0001,volume:100,
    relative_volume:1,vwap:100.5,mean_close:100.5,above_vwap:false,above_mean:false,high:true,low:false,reason:null}));
  const group=(name,n)=>({name,expected:n,observed:n,weight:n/50,advances:n,declines:0,unchanged:0,covered:n/50,
    contribution:n/10000,ratio:null,net_fraction:1,weighted_net:1,equal_return:.005,weighted_return:.005,
    dispersion:0,weighted_dispersion:0,above_vwap:0,above_mean:0,highs:n,lows:0,relative_volume:1});
  const result={start:iso(-300000),end:iso(0),index_return:.005,members:rows,total:group('ALL',50),
    sectors:Array.from({length:5},(_,i)=>group('S'+i,10)),unobserved_weight:0,residual:0,cash_yield:0,
    weight_hhi:.02,top_eight_weight:.16,top_eight_gross_share:.16,participation:'confirms',
    history:Array.from({length:5},(_,i)=>({end:iso(-240000+i*60000),advances:50,declines:0,unchanged:0,
      contribution:.005,covered:1}))};
  return {anchor,raw:{id:'c'.repeat(64),body:{source:'f'.repeat(64),version:1,
    classification:'synthetic-breadth',execution:'disabled',signal:'NO SIGNAL',request:{anchor:anchor.id,late:false},
    cases:['broad','concentrated'].map(shape=>structuredClone({shape,inputs,result}))}}};
}

test('A paired study requires the requested chain, ID and delay selection',()=>{
  const {anchor,raw}=fixture();
  assert.equal(parseBreadth(raw,anchor,false).id,raw.id);
  assert.equal(parseBreadth(raw,anchor,raw.id).id,raw.id);
  assert.throws(()=>parseBreadth(raw,anchor,true));
  assert.throws(()=>parseBreadth(raw,anchor,'d'.repeat(64)));
  assert.throws(()=>parseBreadth(raw,{...anchor,id:'e'.repeat(64)},false));
  assert.throws(()=>breadthExport('invalid/key'));
  raw.body.execution='enabled';
  assert.throws(()=>parseBreadth(raw,anchor,false));
});

test('Invalid clocks, missing rows, fabricated totals and inconsistent membership are rejected',()=>{
  for(const corrupt of [
    c=>{c.inputs.members[0].prints[19].received='2026-12-14T05:00:02Z';},
    c=>{c.inputs.members[2].known=c.inputs.cutoff;},c=>{c.inputs.members[0].prints.pop();},
    c=>{c.inputs.members[0].float_shares*=2;},c=>{c.result.sectors.pop();},
    c=>{c.result.total.advances=10;},c=>{c.result.members[1].contribution=1;},
    c=>{c.result.residual=.1;},c=>{c.result.history[2].end=c.inputs.cutoff;},
    c=>{c.result.members[0].reason='missing_trade';},c=>{c.result.members[2].weight=-1;},
  ]){
    const {anchor,raw}=fixture();
    corrupt(raw.body.cases[1]);
    assert.throws(()=>parseBreadth(raw,anchor,false));
  }
});
