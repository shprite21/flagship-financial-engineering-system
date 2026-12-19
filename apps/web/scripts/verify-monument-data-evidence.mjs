// Test retained EOD data and an actual local CLI redacted fixture without contacting a provider.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {openPreview} from './serve-built.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE||'playwright');
const engineDir=fileURLToPath(new URL('../../engine/',import.meta.url));
const python=process.env.Q_ENGINE_PYTHON||join(engineDir,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const receiptBytes=execFileSync(python,['-B','-m','data.upstox_private_chain','fixture'],{
  cwd:process.env.Q_UPSTOX_FIXTURE_ENGINE_DIR||engineDir,timeout:30000,windowsHide:true,
});
const fixture=JSON.parse(receiptBytes);
assert.equal(fixture.classification,'synthetic-golden');
const {app}=await openPreview();
let browser;
try{
  browser=await chromium.launch(process.env.Q_E2E_BROWSER_EXECUTABLE
    ?{executablePath:process.env.Q_E2E_BROWSER_EXECUTABLE}
    :{channel:process.env.Q_E2E_BROWSER_CHANNEL||'msedge'});
  const context=await browser.newContext({viewport:{width:1440,height:900}});
  const foreign=[], errors=[], requests=[];
  await context.route('**/*',route=>{
    const url=route.request().url();
    if(new URL(url).origin===app.origin)return route.continue();
    foreign.push(url);
    return route.abort();
  });
  const page=await context.newPage();
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',request=>requests.push({
    path:new URL(request.url()).pathname,body:request.postData()||'',
  }));
  await page.goto(app.origin+'/monument');
  await page.getByText('Analysis ready',{exact:true}).first().waitFor();
  const loadedArchive=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/monument/coverage'));
  await page.getByRole('button',{name:'Data access',exact:true}).click();
  const release=await (await loadedArchive).json();
  const dialog=page.getByRole('dialog',{name:'Data access',exact:true});
  const daily=dialog.getByRole('region',{name:'NSE end-of-day evidence',exact:true});
  const selection=daily.getByLabel('Archived NSE session',{exact:true});
  await selection.waitFor();
  await daily.getByText('Not supplied',{exact:true}).waitFor();
  assert.equal(await selection.inputValue(),release.reports.at(-1).session);
  assert.equal(await daily.locator('time').getAttribute('datetime'),release.reports.at(-1).received);
  const earlier=release.reports[0];
  await selection.selectOption(earlier.session);
  assert.equal(await daily.locator('time').getAttribute('datetime'),earlier.received);

  await dialog.getByRole('button',{name:'Upstox REST chain',exact:true}).click();
  const rest=dialog.getByRole('region',{name:'Upstox REST chain evidence',exact:true});
  const picker=rest.getByLabel('Read redacted Upstox receipt',{exact:true});
  async function selectReceipt(buffer){
    await picker.setInputFiles({name:'local-redacted-receipt.json',mimeType:'application/json',buffer});
  }
  await rest.getByText('No local sample reviewed.',{exact:false}).waitFor();
  await selectReceipt(receiptBytes);
  await rest.getByText('Synthetic golden receipt · Schema accepted locally',{exact:true}).waitFor();
  await rest.getByText('Golden fixture only. No authenticated access shown.',{exact:true}).waitFor();
  assert.deepEqual(await rest.locator('time').evaluateAll(ns=>ns.map(n=>n.dateTime)),
    [fixture.request_started_at,fixture.received_at]);
  await rest.getByText('Unknown',{exact:true}).waitFor();
  await rest.getByText('Not supplied',{exact:true}).waitFor();

  // A deliberately synthetic, altered report is never treated as authorization.
  const claimed={...fixture,classification:'private-live-rest-response',authorization:'http_response_accepted'};
  await selectReceipt(Buffer.from(JSON.stringify(claimed)));
  await rest.getByText('Account entitlement and purpose, retention and sharing rights are not verified here.',{exact:false}).waitFor();
  await rest.getByText('Unknown',{exact:true}).waitFor();

  for(const wrong of [
    Buffer.from(JSON.stringify({...fixture,exchange_event_time:true})),
    Buffer.from(JSON.stringify({...fixture,quotes:[]})),
    Buffer.from(JSON.stringify({...fixture,counts:{...fixture.counts,contracts_observed:fixture.counts.contracts_observed+1}})),
    Buffer.from('{"scope":"owner-private",'+JSON.stringify(fixture).slice(1)),
    Buffer.alloc(16385,32),
  ]){
    await selectReceipt(wrong);
    await rest.getByRole('alert').waitFor();
    assert.equal(await rest.locator('time').count(),0);
  }
  await rest.getByRole('button',{name:'Clear receipt',exact:true}).click();
  await rest.getByText('No local sample reviewed.',{exact:false}).waitFor();
  await dialog.getByText('NO SIGNAL · Execution disabled.',{exact:true}).waitFor();
  await dialog.getByRole('button',{name:'NSE end of day',exact:true}).click();
  assert.equal(await selection.inputValue(),earlier.session);
  assert.equal(await daily.locator('time').getAttribute('datetime'),earlier.received);
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  assert.deepEqual(foreign,[]);
  assert.ok(!requests.some(r=>r.path.includes('/option/chain')||r.body.includes(fixture.snapshot_id)));
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({verified:true,build:app.build,eodReports:release.reports.length,
    restoredSelectedSession:true,redactedCliReceipt:true,uploadNeverSent:true,exchangeBookClock:'unknown',
    authorizationNeverGranted:true,signal:'NO SIGNAL',execution:'disabled'}));
} finally {
  await browser?.close();
  await app.close();
}
