// Exercise both clocks in isolated, artificial accounts using the real gateway and Python bridge.
import assert from 'node:assert/strict';
import {once} from 'node:events';
import {mkdir,writeFile} from 'node:fs/promises';
import path from 'node:path';

export async function verifyDailyRoutes(page,engine,directory,output){
  const groups={stocks:['M&M.NS'],etf:['NIFTYBEES.NS']};
  const instant=Date.now();
  const iso=n=>new Date(instant+n).toISOString();
  const date=n=>iso(n*86400000).slice(0,10);
  const store=async(scope,feed)=>writeFile(path.join(directory,scope,'fyers-IN-1d.json'),JSON.stringify(feed));
  const feeds={};
  for(const scope of Object.keys(groups)){
    await mkdir(path.join(directory,scope),{recursive:true});
    const sessions=[-2,-1,2].map(n=>({date:date(n),open:date(n)+'T03:45:00Z',
      close:date(n)+(scope==='stocks'?'T10:15:00Z':'T10:00:00Z'),settlement:date(n+1)+'T11:00:00Z'}));
    feeds[scope]={provider:'fyers',market:'IN',interval:'1d',price_basis:'raw',
      source:'Synthetic routing fixture '+scope,generated_at:iso(0),calendar_version:'test-'+scope,
      rules_version:'offline',actions_complete_through:iso(3600000),sessions,
      bars:sessions.slice(0,2).map(s=>({symbol:groups[scope][0],session:s.date,start:s.open,end:s.close,
        received_at:iso(-1200000),open:100,high:102,low:98,close:101,volume:4000}))};
    await store(scope,feeds[scope]);
  }
  await writeFile(path.join(directory,'fyers-IN-1d.routes.json'),JSON.stringify(groups));
  const ids=await page.evaluate(async groups=>{
    const ids={};
    for(const [name,universe] of Object.entries({...groups,mixed:[...groups.stocks,...groups.etf]})){
      const response=await fetch('/integrations/engine/api/paper/deployments',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({
          name:'Test '+name,market:'IN',currency:'INR',provider:'fyers',universe,
          strategies:[{name,adapter:'allocation',reference:'fixture',parameters:{weights:{[universe[0]]:.1}}}]
        })});
      if(!response.ok)throw Error('Cannot prepare routing fixture '+response.status);
      ids[name]=(await response.json()).id;
    }
    return ids;
  },groups);
  const check=async(scope,expected)=>{
    const account=page.getByRole('combobox',{name:/^Paper account/});
    await account.selectOption(ids[scope]);
    const response=page.waitForResponse(r=>r.url().endsWith('/'+ids[scope]+'/readiness'));
    await page.getByRole('button',{name:'Check readiness'}).click();
    const data=await (await response).json();
    await page.getByText(expected,{exact:false}).first().waitFor({timeout:8000});
    return data;
  };
  await page.reload({waitUntil:'commit'});
  for(const [name,time] of [['stocks','15:45'],['etf','15:30']]){
    await page.setViewportSize({width:name==='stocks'?1440:390,height:900});
    const ready=await check(name,'Scheduled close '+time+' IST');
    assert.equal(ready.daily_feed.source,feeds[name].source);
    const summary=page.getByRole('status').filter({hasText:'Scheduled close '+time});
    await summary.scrollIntoViewIfNeeded();
    assert.ok(await summary.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.getBoundingClientRect().right<=innerWidth+1));
    await page.screenshot({path:path.join(output,'daily-'+name+'.png')});
    await page.getByRole('button',{name:'Activate paper'}).click();
    await page.getByRole('button',{name:'Pause & cancel pending'}).waitFor({timeout:8000});
  }
  assert.equal((await check('mixed','one configured daily feed')).ready,false);
  const exit=once(engine.child,'exit');
  engine.stop();
  await exit;
  await engine.start();
  await page.reload({waitUntil:'commit'});
  await store('stocks',{...feeds.stocks,generated_at:iso(-10000)});
  assert.equal((await check('stocks','feed moved backwards')).ready,false);
  assert.equal((await check('etf','Scheduled close 15:30 IST')).ready,true);
  await store('stocks',{...feeds.stocks,generated_at:iso(-600000)});
  assert.equal((await check('stocks','heartbeat is stale')).ready,false);
  await store('stocks',{...feeds.stocks,bars:feeds.stocks.bars.slice(1)});
  assert.equal((await check('stocks','one configured daily feed')).ready,false);
  await store('stocks',feeds.stocks);
  assert.equal((await check('stocks','Scheduled close 15:45 IST')).ready,true);
}
