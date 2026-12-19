import test from 'node:test';
import assert from 'node:assert/strict';
import {EngineBridge} from '../engine.mjs';

const route='/api/research/monument/candidate-rank';
const key='a'.repeat(64);

function response(){
  return {once(){},writeHead(status,headers){this.status=status;this.headers=headers;},end(){}};
}

test('candidate rank engine permits only typed, bounded routes',async()=>{
  const bridge=new EngineBridge();
  bridge.start=()=>assert.fail('invalid request reached engine');
  for(const [method,path] of [['GET',route],['POST',route+'/'+key],['POST',route+'/bad/review'],
    ['POST',route+'/'+key+'/review?provider=live'],['GET',route+'/'+key+'/export?raw=1'],
    ['POST',route+'/import'],['DELETE',route+'/'+key],['POST',route+'/'+key+'/orders'],
    ['POST',route+'/'+key+'/reviews'],['GET',route+'/restore']]){
    const r=response();
    await bridge.forward({method},r,path);
    assert.equal(r.status,404,path);
  }
  for(const suffix of ['', '/restore', '/'+key+'/review']){
    const header=response(), chunked=response();
    await bridge.forward({method:'POST',headers:{'content-length':'1025'}},header,route+suffix);
    assert.equal(header.status,413);
    await bridge.forward({method:'POST',headers:{},async *[Symbol.asyncIterator](){
      yield Buffer.alloc(1024);yield Buffer.alloc(1);
    }},chunked,route+suffix);
    assert.equal(chunked.status,413);
  }
});

test('scope reaches the bridge with closed-loop token, bounded selections and attachment name',async t=>{
  const bridge=new EngineBridge();
  bridge.start=async()=> 'http://127.0.0.1:5274';
  const calls=[];
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    calls.push({url,options});
    return new Response(null,{status:200,headers:{'Content-Type':'application/json',
      ...(url.endsWith('/export') ? {'Content-Disposition':'attachment; filename="monument-candidate-rank-'+key+'.json"'} : {})}});
  });
  const paths=[['POST',route],['POST',route+'/'+key+'/review'],['GET',route+'/'+key],
    ['GET',route+'/'+key+'/export'],['POST',route+'/restore']];
  for(const [method,path] of paths){
    const r=response();
    await bridge.forward({method,headers:{},async *[Symbol.asyncIterator](){yield Buffer.from('{}');}},r,path);
    assert.equal(r.status,200);
    assert.equal(r.headers['Cache-Control'],'no-store');
    if(path.endsWith('/export')) assert.match(r.headers['Content-Disposition'],/monument-candidate-rank/);
  }
  assert.equal(calls.length,paths.length);
  for(const {url,options} of calls){
    assert.ok(url.startsWith('http://127.0.0.1:5274'+route));
    assert.equal(options.headers['x-q-engine-token'],bridge.token);
    assert.equal(options.body?.toString(),options.method==='GET'?undefined:'{}');
  }
});
