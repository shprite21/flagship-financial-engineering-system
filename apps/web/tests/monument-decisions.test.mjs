import assert from 'node:assert/strict';
import {registerHooks} from 'node:module';
import test from 'node:test';
import {chartLink,chartStudy} from '../lib/monument-tape.ts';

// Resolve the same two TypeScript imports as the Vite bundler during native Node tests.
const hooks=registerHooks({
  resolve(path,context,resolve){
    return resolve(['./monument','./monument-forecast'].includes(path)?path+'.ts':path,context);
  },
});
const {decisionExport,fetchDecision}=await import('../lib/monument-decisions.ts');
hooks.deregister();

const id='1'.repeat(64), cursor={id,minute:30};
const view={cursor,name:'NIFTY-20261218-25000-CE',width:1,zoom:30,underlying:'spot',side:'CE'};

test('a chart has at most one study and drops decision state after the last complete horizon',()=>{
  const url=new URL('http://localhost/monument?snapshot='+id+'&decision='+id+'&attribution='+id);
  assert.equal(chartStudy(url,cursor),'decision');
  assert.equal(chartLink(url,view).searchParams.has('attribution'),false);
  assert.equal(chartLink(url,{...view,cursor:{id,minute:44}}).searchParams.get('decision'),id);
  assert.equal(chartLink(url,{...view,cursor:{id,minute:45}}).searchParams.has('decision'),false);
  for(const key of ['decision','momentum','forecast','attribution'])url.searchParams.set(key,id);
  assert.equal(chartStudy(url,cursor),'forecast');
  const query=chartLink(url,view).searchParams;
  assert.equal(query.get('attribution'),id);
  assert.equal(query.has('momentum')||query.has('decision'),false);
  assert.equal(chartLink(url).search,'?snapshot='+id);
});

test('decision requests reject malformed references locally and send only tape metadata',async t=>{
  const calls=[], signal=new AbortController().signal;
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    calls.push({url,...options});
    return Response.json({id,issue:{execution:'enabled'},review:null});
  });
  for(const bad of ['../orders','',id+'?run=1',id.slice(1),'A'.repeat(64)]){
    assert.throws(()=>decisionExport(bad));
    await assert.rejects(fetchDecision(cursor,{}, {id:bad},signal));
    await assert.rejects(fetchDecision({...cursor,id:bad},{},null,signal));
  }
  for(const minute of [0,45,'44',1.01])
    await assert.rejects(fetchDecision({id,minute},{},null,signal));
  assert.equal(calls.length,0);
  for(const task of [null,{id},{frozen:{id}}])await assert.rejects(fetchDecision(cursor,{},task,signal));
  const base='/integrations/engine/api/research/monument/decisions';
  assert.deepEqual(calls.map(c=>c.url),[base,base+'/'+id,base+'/'+id+'/reviews']);
  assert.deepEqual(JSON.parse(calls[0].body),{tape:id,minute:30});
  assert.equal(calls[1].body,undefined);
  assert.deepEqual(JSON.parse(calls[2].body),{tape:id});
  assert.ok(calls.every(c=>c.signal===signal&&c.cache==='no-store'));
  assert.equal(decisionExport(id),base+'/'+id+'/export');
});
