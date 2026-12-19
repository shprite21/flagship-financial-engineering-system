import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,writeFile,rm,mkdir} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {paperFeed,readEnvelope,RestrictedFeed} from '../paper-feed.mjs';
import {createGateway} from '../server.mjs';
import {once} from 'node:events';

test('private paper callback enforces FYERS purpose limits even with a valid token',async t=>{
  const token='local-fixture';
  const gateway=createGateway({engine:{token,stop(){}},codex:{stop(){}},privateCallbacks:true});
  gateway.listen(0,'127.0.0.1');
  await once(gateway,'listening');
  t.after(()=>gateway.close());
  const url='http://127.0.0.1:'+gateway.address().port+'/internal/paper-feed?provider=fYeRs&market=IN&interval=1d&symbol=ABC.NS';
  assert.equal((await fetch(url)).status,403);
  const response=await fetch(url,{headers:{'x-q-engine-token':token}});
  assert.equal(response.status,409);
  assert.match((await response.json()).error,/section 11/);
});

test('daily routing requires complete disjoint groups and preserves unsplit legacy feeds',async t=>{
  const root=await mkdtemp(path.join(os.tmpdir(),'daily-route-'));
  t.after(()=>rm(root,{recursive:true,force:true}));
  const file='fyers-IN-1d.json';
  const read=(...symbols)=>readEnvelope('fyers','IN','1d',root,symbols);
  await assert.rejects(()=>paperFeed('fyers','IN','1d',root,['M&M.NS']),RestrictedFeed);
  const write=(name,data)=>writeFile(path.join(root,name),JSON.stringify(data));
  const config='fyers-IN-1d.routes.json';
  const groups={stocks:['M&M.NS','BBB.NS'],etf:['ETF.NS']};
  function feed(source,symbols){
    return {source,provider:'fyers',market:'IN',interval:'1d',price_basis:'raw',
      generated_at:'2026-12-07T11:00Z',sessions:[{date:'2026-12-07',close:'2026-12-07T10:00Z'}],
      bars:symbols.map(symbol=>({symbol,session:'2026-12-07'}))};
  }
  try{
    await write(file,feed('legacy',groups.stocks));
    assert.equal((await read('M&M.NS')).source,'legacy');
    for(const [group,symbols] of Object.entries(groups)){
      await mkdir(path.join(root,group));
      await write(path.join(group,file),feed(group,symbols));
    }
    await assert.rejects(read('M&M.NS'));
    await write(config,groups);
    const feeds=await Promise.all([read('M&M.NS'),read('ETF.NS'),read('BBB.NS','M&M.NS')]);
    assert.deepEqual(feeds.map(f=>f.source),['stocks','etf','stocks']);
    for(const invalid of [[],['X.NS'],['M&M.NS','ETF.NS'],['BBB.NS','BBB.NS']])
      await assert.rejects(read(...invalid));
    await write(config,{...groups,etf:['ETF.NS','M&M.NS']});
    await assert.rejects(read('M&M.NS'));
    await write(config,groups);
    for(const symbols of [['BBB.NS'],['BBB.NS','BBB.NS'],['ETF.NS'],[]]){
      await write(path.join('stocks',file),feed('stocks',symbols));
      await assert.rejects(read('BBB.NS'));
      assert.equal((await read('ETF.NS')).source,'etf');
    }
  }finally{
    await rm(path.join(root,'stocks',file));
  }
  await assert.rejects(read('M&M.NS'));
});

test('paper feeds are explicit and never fall back to historical caches',async()=>{
  const root=await mkdtemp(path.join(os.tmpdir(),'q-paper-feed-'));
  try{
    await assert.rejects(()=>paperFeed('../secret','US','1d',root),/Invalid/);
    await assert.rejects(()=>paperFeed('missing','US','1d',root),/not configured/);
    const input={provider:'fixture',market:'US',interval:'1d',price_basis:'raw',source:'synthetic test fixture'};
    await writeFile(path.join(root,'fixture-US-1d.json'),JSON.stringify(input));
    assert.deepEqual(await paperFeed('fixture','US','1d',root),input);
    await writeFile(path.join(root,'fixture-US-1d.json'),JSON.stringify({...input,price_basis:'adjusted'}));
    await assert.rejects(()=>paperFeed('fixture','US','1d',root),/mismatch/);
  }finally{await rm(root,{recursive:true,force:true});}
});
