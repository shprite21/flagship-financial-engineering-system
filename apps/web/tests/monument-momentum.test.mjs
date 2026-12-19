import {test} from 'node:test';
import assert from 'node:assert/strict';
import {fetchMomentum,momentumExport,parseMomentum} from '../lib/monument-momentum.ts';
import {chartLink} from '../lib/monument-tape.ts';

const key='9'.repeat(64), frame={id:key,minute:30}, base='/integrations/engine/api/research/monument/momentum';
const {signal}=new AbortController();

test('momentum sends only the current tape, closed minute and selected activity scenario',async t=>{
  const calls=[];
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    calls.push({url,...options});
    return new Response('{}',{status:options.method==='POST'?409:404});
  });
  for(const id of ['../orders',key+'?raw=true','',key.slice(1),'https://example.invalid']){
    assert.throws(()=>momentumExport(id));
    await assert.rejects(fetchMomentum(frame,{id},signal));
  }
  for(const minute of [0,61,1.5,'30'])
    await assert.rejects(fetchMomentum({...frame,minute},{scenario:'normal'},signal));
  await assert.rejects(fetchMomentum(frame,{scenario:'live'},signal));
  assert.equal(calls.length,0);
  await assert.rejects(fetchMomentum(frame,{scenario:'late',orders:true},signal),/local engine/);
  await assert.rejects(fetchMomentum(frame,{id:key},signal),/missing/);
  assert.equal(calls.length,2);
  assert.equal(calls[0].url,base);
  assert.deepEqual(JSON.parse(calls[0].body),{tape:key,minute:30,scenario:'late'});
  assert.equal(calls[1].url,base+'/'+key);
  assert.equal(momentumExport(key),base+'/'+key+'/export');
  assert.ok(calls.every(c=>c.cache==='no-store'&&c.signal===signal));
});

test('malformed evidence fails closed and leaving the chart clears the study bookmark',async t=>{
  const raw={id:key,body:{classification:'synthetic-activity',execution:'disabled',history:[]}};
  assert.throws(()=>parseMomentum(raw,frame,{id:key}));
  t.mock.method(globalThis,'fetch',async()=>Response.json(raw));
  await assert.rejects(fetchMomentum(frame,{id:key},signal));
  const url=new URL('http://localhost/monument?snapshot='+key+'&momentum='+key+'&tape='+key);
  assert.equal(chartLink(url).search,'?snapshot='+key);
});
