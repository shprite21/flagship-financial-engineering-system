// Open an isolated stopped paper account through the normal terminal, gateway and engine.
import assert from 'node:assert/strict';
import {verifyDailyRoutes} from './verify-daily-routes.mjs';
import {readEnvelope} from '../../gateway/paper-feed.mjs';
import {verifyPersistence} from './verify-persistence.mjs';
import {execFileSync,spawn} from 'node:child_process';
import {once} from 'node:events';
import {copyFile,mkdir,mkdtemp,readdir,readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {createServer} from 'node:net';
import path from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {fileURLToPath} from 'node:url';

const web=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const root=path.resolve(web,'../..'), engineDir=path.join(root,'apps/engine');
const python=process.env.Q_ENGINE_PYTHON||path.join(engineDir,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE||'playwright');
const base=path.join(root,'outputs/verification');
await mkdir(base,{recursive:true});
const output=await mkdtemp(path.join(base,'paper-costs-'));
const fixture=path.join(output,'fixture');
const bonus=process.argv.includes('--bonus');
const scenario=bonus?'test_split_and_bonus_keep_unsellable_exposure_until_release[2-4-False]':'test_shortfall_replays_partial_buy_sell_and_missing_arrival[True]';
execFileSync(python,['-m','pytest','-q','tests/test_paper_trading.py::'+scenario,
  '--basetemp',fixture],{cwd:engineDir,windowsHide:true,stdio:'inherit'});
const paper=(await readdir(fixture)).find(name=>name.startsWith(scenario.slice(0,28)));
assert.ok(paper);
for(const key of Object.keys(process.env)){
  if(/GROWW|ANGEL|SMARTAPI|IBKR|ALPACA|MASSIVE|TOKEN|API_KEY|API_SECRET|PASSWORD/i.test(key)) delete process.env[key];
}
Object.assign(process.env,{Q_PAPER_DATA:path.join(fixture,paper),Q_FLAGSHIP_DATA:path.join(output,'research'),
  Q_PERSONAL_DATA:path.join(output,'personal'),Q_ENGINE_PYTHON:python,WRANGLER_SEND_METRICS:'false',CLOUDFLARE_CF_FETCH_ENABLED:'false'});
let archived;
if(process.env.Q_SLEEVE_CHECK_DIR){
  const source=path.resolve(process.env.Q_SLEEVE_CHECK_DIR);
  archived=JSON.parse(await readFile(path.join(source,'job.json'),'utf8'));
  assert.match(archived.run_id,/^\d{8}T\d{6}Z-[a-f0-9]{8}$/);
  assert.equal(archived.status,'completed');
  assert.deepEqual(archived.request.sleeves.map(s=>s.budget),[65,35]);
  const dest=path.join(process.env.Q_FLAGSHIP_DATA,'experiments',archived.run_id);
  await mkdir(dest,{recursive:true});
  for(const name of ['job.json','result.json','prices.csv','benchmark.csv'])
    await copyFile(path.join(source,name),path.join(dest,name));
}
const probe=createServer();
probe.listen(0,'127.0.0.1');await once(probe,'listening');
const port=probe.address().port;
await new Promise(resolve=>probe.close(resolve));
process.env.Q21_WEB_PORT=String(port);
const {createGateway}=await import('../../gateway/server.mjs');
const {EngineBridge}=await import('../../gateway/engine.mjs');
const {MarketDataService}=await import('../../gateway/market-data.mjs');
const engine=new EngineBridge();
const market=new MarketDataService({root:path.join(output,'market'),request:async()=>{throw new Error('Offline paper fixture');}});
const paperDirectory=path.join(output,'feeds');
// This verification process writes only synthetic fixtures in its own temporary profile.
const gateway=createGateway({engine,market,paperDirectory,readFeed:readEnvelope,codex:{stop(){}}});
gateway.listen(0,'127.0.0.1');await once(gateway,'listening');
process.env.Q21_GATEWAY_PORT=String(gateway.address().port);
const origin='http://127.0.0.1:'+port;
let browser,site,page,log='';
try{
  site=spawn(process.execPath,[path.join(web,'node_modules/vinext/dist/cli.js'),'dev','--port',String(port)],
    {cwd:web,windowsHide:true,stdio:['ignore','pipe','pipe']});
  for(const stream of [site.stdout,site.stderr])stream.on('data',chunk=>{log=(log+chunk).slice(-2000);});
  let ready=false;
  for(let i=0;i<120&&!ready;i++){
    if(site.exitCode!==null)throw new Error(log);
    try{ready=(await fetch(origin,{signal:AbortSignal.timeout(1500)})).ok;}catch{}
    if(!ready)await delay(500);
  }
  assert.ok(ready,log);
  if(process.argv.includes('--project')){
    const project=spawn(process.execPath,[path.join(web,'scripts/project-e2e.cjs'),origin,output],
      {cwd:web,windowsHide:true,stdio:'inherit'});
    const [code]=await once(project,'exit');
    assert.equal(code,0,output);
  }else{
  browser=await chromium.launch({channel:process.env.Q_E2E_BROWSER_CHANNEL||'msedge'});
  page=await browser.newPage({viewport:{width:1440,height:900}});
  page.setDefaultTimeout(60000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
  await page.goto(origin+'/?page=Research%20evidence',{waitUntil:'commit'});
  const history=page.getByRole('region',{name:'NSE identifier history'});
  const audit=page.getByRole('region',{name:'NSE session and price audit'});
  const auditedDate=audit.getByRole('combobox',{name:'Audited session'});
  await auditedDate.waitFor();
  assert.equal(await auditedDate.inputValue(),'2026-12-11');
  const windowSelect=audit.getByRole('combobox',{name:'Audit window'});
  assert.equal(await auditedDate.locator('option').count(),135);
  for(const width of [1440,390]){
    await page.setViewportSize({width,height:900});
    await auditedDate.selectOption('2026-06-30');
    await audit.getByText(/Stock continuous close 15:30 IST/).waitFor();
    await audit.getByText(/Clearing settlement 2026120 was scheduled for 2026-07-01/).waitFor();
    await audit.getByText(/Cash report acquired 2026-12-13/).waitFor();
    await audit.getByText(/9 historical decisions/).waitFor();
    assert.equal(await audit.getByText(/First report in this window/).count(),2);
    assert.match(await audit.getByRole('link',{name:'NSE Clearing schedule'}).getAttribute('href'),/CMPT74047.pdf$/);
    await audit.locator('summary').first().click();
    assert.ok(await audit.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.getBoundingClientRect().right<=innerWidth+1));
    await page.screenshot({path:path.join(output,'nse-warmup-'+width+'.png')});
    await audit.locator('summary').first().click();
    const replay=audit.getByRole('region',{name:'Historical paper replay'});
    await replay.scrollIntoViewIfNeeded();
    await replay.screenshot({path:path.join(output,'nse-replay-'+width+'.png')});
    await audit.getByRole('button',{name:'Latest session'}).click();
    assert.equal(await auditedDate.inputValue(),'2026-12-11');
    await auditedDate.selectOption('2026-08-31');
    await windowSelect.selectOption('recent');
    assert.equal(await auditedDate.inputValue(),'2026-12-11');
    assert.equal(await auditedDate.locator('option').count(),70);
    assert.equal(await audit.getByRole('region',{name:'Historical paper replay'}).count(),0);
    await auditedDate.selectOption('2026-11-04');
    await audit.getByText(/ASIANPAINT.NS.*First report in this window 2026-10-30/).waitFor();
    await windowSelect.selectOption('full');
    await auditedDate.selectOption('2026-07-31');
    await audit.getByText(/Stock continuous close 15:30 IST/).waitFor();
    for(const [day,number,settlement,close] of [['2026-08-03',2026144,'2026-08-04','15:35'],
      ['2026-09-01',2026165,'2026-09-02','15:35'],
      ['2026-11-08',2026211,'2026-11-09','15:35'],['2026-12-11',2026234,'2026-12-14','15:45']]){
      await auditedDate.selectOption(day);
      await audit.getByText('Clearing settlement '+number+' was scheduled for '+settlement,{exact:false}).waitFor();
      await audit.getByText('Stock auction close '+close,{exact:false}).waitFor();
      assert.equal(await audit.getByRole('link',{name:'Special payout notice'}).count(),day==='2026-11-08'?1:0);
    }
    for(const [i,expected] of ['Listing 2022-09-22','Listing unconfirmed in this report'].entries()){
      await history.getByRole('combobox',{name:'Security'}).selectOption(String(i));
      const cutoff=history.getByRole('combobox',{name:'Disclosure cutoff'});
      assert.equal(await cutoff.inputValue(),'0');
      assert.equal(await history.getByText(/cash file still used/).count(),i===0?1:0);
      const basis=history.getByRole('combobox',{name:'Identifier evidence'});
      await basis.selectOption('0');
      assert.equal(await history.getByText('Unavailable',{exact:true}).count(),i===0?3:2);
      assert.ok(await history.getByText(i===0?'INE918I01026':'INE296A01032',{exact:true}).count()>0);
      assert.equal(await history.getByText(/cash file still used/).count(),0);
      await basis.selectOption('1');
      assert.equal(await history.getByText('Unavailable',{exact:true}).count(),i===0?6:4);
      assert.equal(await history.getByRole('link',{name:'NSE listing notice'}).count(),0);
      await basis.selectOption('2');
      assert.equal(await history.getByText('Unavailable',{exact:true}).count(),0);
      await cutoff.selectOption('1');
      await history.getByText(/Report withheld/).waitFor();
      assert.equal(await history.getByRole('link',{name:'Company report'}).count(),0);
      await cutoff.selectOption('2');
      await history.getByText(expected,{exact:false}).waitFor();
      const admission=history.getByRole('region',{name:'Bonus admission evidence'});
      assert.equal(await admission.count(),i===1?1:0);
      if(i===1){
        const selector=admission.getByLabel('Admission cutoff');
        await admission.getByText(/No matching evidence/).waitFor();
        await selector.selectOption('1');
        await admission.getByText(/Original annexure INE296A01024/).waitFor();
        assert.equal(await admission.getByRole('link',{name:'ISIN correction'}).count(),0);
        await selector.selectOption('2');
        await admission.getByText(/Corrected ISIN INE296A01032/).waitFor();
        assert.equal(await admission.getByText(/Exchange admission effective/).count(),0);
        await selector.selectOption('5');
        await admission.getByText(/Exchange admission effective 2025-06-18/).waitFor();
        assert.equal(await admission.getByText(/EQ file 2025-06-18/).count(),0);
        await selector.selectOption('7');
        await admission.getByText(/No matching evidence/).waitFor();
        assert.equal(await admission.getByRole('link').count(),0);
        await selector.selectOption('8');
        await admission.getByText(/EQ file 2025-06-18 · INE296A01032/).waitFor();
        await admission.getByText(/Inventory stays locked/).waitFor();
        assert.equal(await admission.getByRole('link').count(),6);
        await admission.scrollIntoViewIfNeeded();
        await admission.screenshot({path:path.join(output,'admission-'+width+'.png')});
      }
      assert.ok(await history.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.getBoundingClientRect().right<=innerWidth+1));
      await history.screenshot({path:path.join(output,'identity-'+width+'-'+i+'.png')});
    }
  }
  await verifyPersistence(page,output);
  await windowSelect.selectOption('recent');
  await page.reload({waitUntil:'commit'});
  await page.getByRole('button',{name:'Inspect synthetic decisions'}).waitFor();
  await history.getByText(/Report withheld/).waitFor();
  assert.equal(await windowSelect.inputValue(),'full');
  assert.equal(await auditedDate.locator('option').count(),135);
  await page.goto(origin+'/?page=Deployments',{waitUntil:'commit'});
  if(bonus){
    const holdings=page.getByRole('table').filter({hasText:'Locked bonus'});
    for(const width of [1440,390]){
      await page.setViewportSize({width,height:900});
      await holdings.waitFor();
      assert.deepEqual((await holdings.locator('tbody tr').first().locator('td').allTextContents()).slice(0,3),['A','474','360']);
      assert.ok(await holdings.evaluate(el=>el.parentElement.getBoundingClientRect().right<=innerWidth+1));
      await holdings.screenshot({path:path.join(output,'bonus-'+width+'.png')});
    }
    await verifyDailyRoutes(page,engine,paperDirectory,output);
    assert.deepEqual(errors,[]);
    console.log(output);
  }else{
  const panel=page.getByRole('region',{name:'Simulated transaction costs'});
  const comparison=page.getByRole('region',{name:'Decision and holdings'});
  const evidenceUrl='**/api/paper/deployments/*/evidence';
  await page.route(evidenceUrl,route=>route.fulfill({status:503,json:{detail:'Offline test interruption'}}),{times:1});
  await comparison.getByRole('button',{name:'Compare positions'}).click();
  await comparison.getByText('Offline test interruption').waitFor();
  await comparison.getByRole('button',{name:'Compare positions'}).click();
  await comparison.getByText(/1 of 3 marks matched a prior target/).waitFor();
  assert.equal(await comparison.getByRole('alert').count(),0);
  await panel.getByRole('button',{name:'Inspect order costs'}).click();
  const results=[];
  for(const width of [1440,390]){
    await page.setViewportSize({width,height:900});
    await comparison.getByText('2026-09-02 20:01:00',{exact:true}).waitFor();
    await comparison.getByText('2026-09-03 13:30:00',{exact:true}).waitFor();
    await comparison.getByText('2026-09-03 20:00:00',{exact:true}).waitFor();
    assert.deepEqual(await comparison.locator('tbody td').allTextContents(),['50.00%','10.89%','-39.11']);
    assert.ok(await comparison.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.getBoundingClientRect().right<=innerWidth+1));
    await comparison.screenshot({path:path.join(output,'comparison-'+width+'.png')});
    const source = page.getByText('Market data source', {exact:true}).locator('..');
    assert.match(await source.innerText(), /explicit deterministic test fixture/);
    assert.ok(await source.evaluate(el => el.getBoundingClientRect().right <= innerWidth + 1));
    await panel.getByLabel('Paper order').selectOption('0');
    await panel.getByText('10 of 45 shares filled',{exact:false}).waitFor();
    await panel.getByText('-$9.80',{exact:true}).waitFor();
    await panel.getByText(/Opening bid \$10.20 \/ ask \$10.40/).waitFor();
    assert.ok(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.getBoundingClientRect().right<=innerWidth+1));
    await panel.screenshot({path:path.join(output,'costs-'+width+'.png')});
    const sale=await panel.getByLabel('Paper order').locator('option').filter({hasText:'SELL'}).first().getAttribute('value');
    await panel.getByLabel('Paper order').selectOption(sale);
    await panel.getByText('$10.20',{exact:true}).waitFor();
    await panel.getByText(/feed recorded no opening quote/).waitFor();
    results.push({width,buy_shortfall:-9.7999,sell_shortfall:10.1999,unobserved_sell_quote:true});
  }
  const key=await page.getByRole('combobox',{name:/^Paper account/}).inputValue();
  const exports=await page.evaluate(async key=>{
    const response=await fetch('/integrations/engine/api/paper/deployments/'+key+'/export');
    if(!response.ok)throw new Error('Paper export failed');
    const data=await response.json();
    return {id:data.id,source:data.source,broker_verified:data.broker_verified,costs:data.transaction_costs,
      comparison:data.monitoring.latest_weight_comparison,matched:data.monitoring.matched_weight_observations,
      marks:data.monitoring.observations,mean_gap:data.monitoring.mean_absolute_weight_deviation};
  },key);
  assert.equal(exports.broker_verified,false);
  assert.equal(exports.costs.orders[0].filled_quantity,10);
  assert.ok(Math.abs(exports.costs.orders[0].total_shortfall+9.7999)<1e-10);
  assert.equal(exports.matched,1);
  assert.equal(exports.marks,3);
  assert.ok(Math.abs(exports.mean_gap-(.5-110/1009.7999))<1e-10);
  await page.reload({waitUntil:'commit'});
  await comparison.getByRole('button',{name:'Compare positions'}).click();
  await comparison.getByText('39.11 pp',{exact:true}).waitFor();
  if(archived){
    await page.goto(origin+'/?page=Portfolio%20engineering',{waitUntil:'commit'});
    await page.getByRole('button',{name:'Prepare prospective paper setup'}).click();
    const mode=page.getByLabel('Account mode');
    const save=page.getByRole('button',{name:'Save frozen draft'});
    const first=page.getByLabel('time_series_momentum budget');
    const second=page.getByLabel('moving_average_trend budget');
    for(const result of results){
      await page.setViewportSize({width:result.width,height:900});
      await mode.selectOption('funded');
      assert.equal(await first.inputValue(),'0.65');
      assert.equal(await second.inputValue(),'0.35');
      const form=page.locator('form').filter({has:mode});
      assert.match(await form.innerText(),/65,000\.00/);
      assert.match(await form.innerText(),/35,000\.00/);
      assert.ok(await form.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.getBoundingClientRect().right<=innerWidth+1));
      await first.evaluate(el=>el.scrollIntoView({block:'center'}));
      await first.locator('../..').locator('..').screenshot({path:path.join(output,'sleeves-'+result.width+'.png')});
      await first.fill('0.61');
      assert.ok(await save.isDisabled());
      await second.fill('0.39');
      assert.ok(await save.isEnabled());
      await mode.selectOption(result.width===390?'strategy':'combined');
      assert.equal(await page.getByLabel(archived.name+' budget').inputValue(),'1');
      result.sleeve_budget_recovery=true;
    }
    await mode.selectOption('funded');
    const saved=page.waitForResponse(r=>r.url().endsWith('/paper/deployments')&&r.request().method()==='POST');
    await save.click();
    const response=await saved;
    assert.equal(response.status(),201);
    const draft=await response.json();
    assert.equal(draft.status,'draft');
    assert.deepEqual(Object.values(draft.accounts).map(a=>a.initial),[65000,35000]);
    assert.equal(draft.config.snapshots[archived.run_id].snapshot_sha256,archived.snapshot_sha256);
    assert.deepEqual(draft.config.snapshots[archived.run_id].request.sleeves,archived.request.sleeves);
    assert.deepEqual(draft.config.spec.strategies.map(s=>s.parameters.sleeves[0].budget),[100,100]);
    await page.reload({waitUntil:'commit'});
    await page.getByRole('combobox',{name:/^Paper account/}).selectOption(draft.id);
    await page.getByRole('heading',{name:'time_series_momentum'}).waitFor();
    await comparison.getByRole('button',{name:'Compare positions'}).click();
    await comparison.getByText(/No eligible comparison yet/).waitFor();
    await page.getByRole('button',{name:'Check readiness'}).click();
    await page.getByText(/failed paper eligibility|needs a paper candidate decision/).waitFor();
    exports.historical_draft={id:draft.id,source:archived.run_id,sha256:archived.snapshot_sha256,
      initial_inr:Object.values(draft.accounts).map(a=>a.initial),review:draft.config.snapshots[archived.run_id].review,
      status:draft.status,reloaded:true,activation_attempted:false};
  }
  assert.deepEqual(errors,[]);
  await writeFile(path.join(output,'checks.json'),JSON.stringify({fixture:'Artificial prices and quotes',results,...exports},null,2));
  console.log(output);
  }
  }
}catch(error){console.error(log,await page?.locator('body').innerText({timeout:2000}).catch(()=>''));throw error;}
finally{
  await browser?.close();
  if(site&&site.exitCode===null){const exited=once(site,'exit');site.kill();await exited;}
  if(engine.child){const exited=once(engine.child,'exit');engine.stop();await exited;}
  gateway.closeAllConnections();await new Promise(resolve=>gateway.close(resolve));
}
