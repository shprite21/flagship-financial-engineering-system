import assert from 'node:assert/strict';
import {test} from 'node:test';
import {directionExport, directionStudy, initial, parseDirection} from '../lib/monument-direction.ts';
import {defaults, fetchVariance, parseVariance, varianceExport} from '../lib/monument-variance.ts';

const key='3'.repeat(64);
const prefix='/integrations/engine/api/research/monument/';
for (const [kind,task,load,link,parse] of [
  ['direction',initial,directionStudy,directionExport,parseDirection],
  ['variance',defaults,fetchVariance,varianceExport,parseVariance],
]) {
  test(kind+' only sends a bounded selection or a local evidence ID',async t=>{
    const calls=[];
    t.mock.method(globalThis,'fetch',async (url,options)=>{
      calls.push({url,...options});
      return new Response('{}',{status:options.method==='POST'?409:404});
    });
    const {signal}=new AbortController();
    for (const id of [key+'?raw=true','../orders','',key.slice(1),'https://example.invalid']) {
      assert.throws(()=>link(id));
      await assert.rejects(load(id,signal));
    }
    for (const change of [{scenario:'live'},{window:160},{orders:[]},{seed:0}])
      await assert.rejects(load({...task,...change},signal));
    assert.equal(calls.length,0);
    await assert.rejects(load(task,signal),/storage/);
    await assert.rejects(load(key,signal),/unavailable/);
    assert.equal(calls.length,2);
    assert.equal(calls[0].url,prefix+kind);
    assert.equal(calls[0].method,'POST');
    assert.deepEqual(JSON.parse(calls[0].body),{window:'rolling',scenario:'complete'});
    assert.equal(calls[1].url,prefix+kind+'/'+key);
    assert.equal(link(key),calls[1].url+'/export');
    assert.ok(calls.every(c=>c.signal===signal&&c.cache==='no-store'));
  });

  test(kind+' rejects incomplete studies and saved profiles without replay evidence',async t=>{
    const saved={id:key,body:{version:1,request:task,signal:'NO SIGNAL',execution:'disabled',
      classification:kind==='direction'?'synthetic-direction':'synthetic-walk-forward',
      protocol:key,source:key,training:[],matches:[],summary:[]}};
    t.mock.method(globalThis,'fetch',async()=>Response.json(saved));
    assert.throws(()=>parse(saved,task));
    await assert.rejects(load(key,new AbortController().signal));
  });
}
