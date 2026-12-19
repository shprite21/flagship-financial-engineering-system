import assert from 'node:assert/strict';
import {test} from 'node:test';
import {names,defaults,attributionExport,parseAttribution} from '../lib/monument-attribution.ts';

function firstClose(){
  const id='a'.repeat(64),book='b'.repeat(64),as_of='2026-12-14T05:06:00Z';
  const frame={book,as_of,history:[{end:as_of}]};
  const terms=names.map((name,i)=>({name,weight:defaults.weights[i]/100,value:defaults.example[i]/100,
    contribution:defaults.weights[i]*defaults.example[i]/10000,missing:null}));
  const body={version:1,source:'c'.repeat(64),classification:'synthetic-diagnostic',
    signal:'NO SIGNAL',execution:'disabled',threshold:.2,request:{book,...structuredClone(defaults)},as_of,
    catalogue:names.map(name=>({name,equation:'test',units:'test',closes:6})),
    history:[{end:as_of,inputs:'d'.repeat(64),prior_end:null,available:1,reason:'warmup',
      change:null,simple:null,slope:null,scale:null,momentum:null}],
    illustrative:{terms,score:.6,agreement:1,coverage:1,adjusted:.6,band:'positive'},
    replay:{score:null,agreement:null,coverage:0,adjusted:null,band:'unavailable',
      terms:terms.map(t=>({...t,contribution:null,value:null,missing:'unavailable'}))}};
  return {saved:{id,body},frame};
}

test('Attribution links only to the requested frozen book and UTC cutoff',()=>{
  const {saved,frame}=firstClose();
  assert.deepEqual(parseAttribution(saved,frame,saved.id),saved);
  assert.deepEqual(parseAttribution(saved,frame,defaults),saved);
  assert.throws(()=>parseAttribution(saved,frame,'9'.repeat(64)));
  assert.throws(()=>parseAttribution(saved,{...frame,book:'e'.repeat(64)},defaults));
  assert.throws(()=>parseAttribution(saved,{...frame,as_of:'2026-12-14T05:07:00Z'},defaults));
  assert.throws(()=>attributionExport('../other'));
});

test('A manual example cannot enable the replay or fabricate availability',()=>{
  for(const corrupt of [
    b=>{b.replay=b.illustrative;},b=>{b.replay.terms[0].value=0;},
    b=>{b.signal='BUY';},b=>{b.execution='enabled';},b=>{b.history[0].scale=.2;},
    b=>{b.history[0].available=26;},b=>{b.request.weights.fill(0);},
    b=>{b.request.example[0]=50;},b=>{b.illustrative.terms[0].weight=.50;},
    b=>{b.illustrative.terms.reverse();},b=>{b.threshold=.25;},
  ]){
    const {saved,frame}=firstClose();
    corrupt(saved.body);
    assert.throws(()=>parseAttribution(saved,frame,defaults));
  }
});
