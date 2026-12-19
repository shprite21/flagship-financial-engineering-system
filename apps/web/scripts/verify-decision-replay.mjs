// Verify the production preview, local gateway and real research engine through the browser.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {openPreview} from './serve-built.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE||'playwright');
const engineDir=fileURLToPath(new URL('../../engine/',import.meta.url));
const python=process.env.Q_ENGINE_PYTHON||join(engineDir,'.venv',
  process.platform==='win32'?'Scripts/python.exe':'bin/python');
const {app,profile}=await openPreview();
console.log(profile);
let browser;
try {
  browser=await chromium.launch(process.env.Q_E2E_BROWSER_EXECUTABLE
    ?{executablePath:process.env.Q_E2E_BROWSER_EXECUTABLE}
    :{channel:process.env.Q_E2E_BROWSER_CHANNEL||'msedge'});
  const context=await browser.newContext({viewport:{width:1440,height:900}});
  await context.route('**/*',route=>new URL(route.request().url()).origin===app.origin?route.continue():route.abort());
  const page=await context.newPage();
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const title='CE / PE decision replay';
  const modal=page.getByRole('dialog',{name:title,exact:true});
  const decisionId=()=>new URL(page.url()).searchParams.get('decision');
  const route='/integrations/engine/api/research/monument/decisions';
  await page.goto(app.origin+'/monument');
  await page.getByText('Analysis ready',{exact:true}).first().waitFor();
  await page.getByRole('button',{name:'Replay charts',exact:true}).click();
  const chart=page.getByRole('dialog',{name:'Linked charts',exact:true});
  await chart.getByRole('img',{name:/30 closed bars/}).nth(1).waitFor();
  const open=chart.getByRole('button',{name:title,exact:true});
  await chart.getByLabel('Delivery scenario').selectOption('delayed');
  await chart.locator('.mn-gap').waitFor();
  const tapeId=new URL(page.url()).searchParams.get('tape');
  const tapeName=join(profile,'tape.json');
  const downloadTape=page.waitForEvent('download');
  await chart.getByRole('link',{name:'Export full simulation'}).click();
  await (await downloadTape).saveAs(tapeName);
  await open.click();
  const table=modal.getByRole('table',{name:'Frozen CE PE candidates'});
  await table.waitFor();
  const frozen=decisionId();
  assert.match(frozen,/^[a-f0-9]{64}$/);
  assert.equal(await table.locator('tbody tr').count(),2);
  assert.equal(await modal.getByRole('table',{name:'Quote-side outcome'}).count(),0);
  async function download(id) {
    const saving=page.waitForEvent('download');
    await modal.getByRole('link',{name:'Export decision evidence'}).click();
    const file=await saving;
    assert.equal(file.suggestedFilename(),'monument-decision-'+id+'.json');
    const name=join(profile,file.suggestedFilename());
    await file.saveAs(name);
    const verified=JSON.parse(execFileSync(python,['-B','-m','monument.decisions',name],
      {cwd:engineDir,encoding:'utf8',timeout:30_000}));
    assert.deepEqual(verified,{id,verified:true,signal:'NO SIGNAL',execution:'disabled'});
    return JSON.parse(await readFile(name,'utf8'));
  }
  const issue=await download(frozen);
  assert.equal(issue.review,null);
  const reveal=modal.getByRole('button',{name:'Reveal synthetic outcome'});
  const outcomesTable=modal.getByRole('table',{name:'Quote-side outcome'});
  assert.equal(await modal.getByRole('table',{name:'Six stress scenarios'}).locator('tbody td').count(),12);
  await page.route('**/decisions/*/reviews',async request=>{
    const response=await request.fetch();
    const json=await response.json();
    json.review.receipts[0].shift();
    await request.fulfill({response,json});
  },{times:1});
  await reveal.click();
  await modal.getByRole('alert').waitFor();
  assert.equal(decisionId(),frozen);
  assert.equal(await outcomesTable.count(),0);
  await modal.getByRole('button',{name:'Retry',exact:true}).click();
  const outcomes=modal.getByRole('table',{name:'Quote-side outcome'});
  await outcomes.waitFor();
  const revealed=decisionId();
  assert.match(revealed,/^[a-f0-9]{64}$/);
  assert.notEqual(revealed,frozen);
  const review=await download(revealed);
  assert.deepEqual(issue.issue,review.issue);
  assert.equal(review.review.issue_id,frozen);
  assert.ok(review.review.outcomes.every(x=>x.status==='matured'));
  const name=id=>join(profile,'monument-decision-'+id+'.json');
  const paired=JSON.parse(execFileSync(python,['-B','-m','monument.decision_pair',name(frozen),tapeName,
    '--review',name(revealed)],{cwd:engineDir,encoding:'utf8',windowsHide:true,timeout:30_000}));
  assert.deepEqual(paired,{verified:true,id:frozen,review:revealed,tape:tapeId,minute:30,signal:'NO SIGNAL',execution:'disabled'});
  for(const [width,height] of [[1366,768],[1440,900],[1920,1080]]){
    await page.setViewportSize({width,height});
    assert.ok(await modal.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.scrollHeight<=el.clientHeight+1&&
      getComputedStyle(el).backgroundColor==='rgb(0, 0, 0)'));
    for(const [tone,expected] of [['gain','rgb(97, 213, 178)'],['loss','rgb(255, 131, 140)']]){
      assert.equal(await modal.locator('[data-pnl='+tone+']').first().evaluate(el=>getComputedStyle(el).color),expected);
    }
    await page.screenshot({path:join(profile,width+'-decision.png')});
  }
  const restored=page.waitForResponse(r=>new URL(r.url()).pathname===route+'/'+revealed&&r.request().method()==='GET');
  await page.reload();
  assert.equal((await restored).status(),200);
  await outcomes.waitFor();
  assert.equal(decisionId(),revealed);
  assert.deepEqual(await download(revealed),review);
  await modal.getByRole('button',{name:'Close decision replay'}).click();
  await modal.waitFor({state:'hidden'});
  assert.equal(decisionId(),null);
  async function seek(minute){
    await chart.getByLabel('Replay minute').fill(String(minute));
    await page.waitForURL(url=>url.searchParams.get('minute')===String(minute));
  }
  for(const minute of [1,17,44]){
    await seek(minute);
    await open.click();
    await table.waitFor();
    if(minute===17)assert.match(await table.innerText(),/missing quote/);
    if(minute<21)assert.match(await table.innerText(),/Needs 21 closes/);
    await reveal.click();
    await outcomes.waitFor();
    assert.match(await outcomes.innerText(),minute<21?/Blocked at issue/:/Quote-priced/);
    await page.keyboard.press('Escape');
    await modal.waitFor({state:'hidden'});
    assert.equal(decisionId(),null);
    assert.equal(await chart.getByLabel('Replay minute').inputValue(),String(minute));
  }
  await seek(45);
  assert.ok(await open.isDisabled());
  await seek(30);
  const unavailable=new URL(page.url());
  unavailable.searchParams.set('decision','0'.repeat(64));
  await page.goto(unavailable.href);
  await page.reload();
  await modal.getByRole('alert').waitFor();
  await modal.getByRole('button',{name:'Freeze current chart'}).click();
  await table.waitFor();
  assert.equal(decisionId(),frozen);
  assert.equal(await outcomes.count(),0);
  const post=(path,body,origin=app.origin)=>fetch(app.origin+route+path,{method:'POST',
    headers:{Origin:origin,'Content-Type':'application/json'},body:JSON.stringify(body)});
  assert.equal((await post('',{extra:'x'.repeat(1024)})).status,413);
  assert.equal((await post('',{},'https://example.invalid')).status,403);
  assert.equal((await post('/'+frozen+'/orders',{})).status,404);
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({verified:true,build:app.build,issue:frozen,review:revealed,outcomes:2,
    paired,minutes:[1,17,30,44],blocked:45,retry:true,exportAndReload:true,signal:'NO SIGNAL',execution:'disabled'}));
} finally {
  await browser?.close();
  await app.close();
}
