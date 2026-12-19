// Verify the production preview, local gateway and real research engine through the browser.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {openPreview} from './serve-built.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE||'playwright');
const engineDir=fileURLToPath(new URL('../../engine/',import.meta.url));
const python=process.env.Q_ENGINE_PYTHON||join(engineDir,'.venv',
  process.platform==='win32'?'Scripts/python.exe':'bin/python');
const {app,profile}=await openPreview();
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
  await chart.getByRole('button',{name:title,exact:true}).click();
  const table=modal.getByRole('table',{name:'Frozen CE PE candidates'});
  await table.waitFor();
  const frozen=decisionId();
  assert.match(frozen,/^[a-f0-9]{64}$/);
  assert.equal(await table.locator('tbody tr').count(),2);
  assert.equal(await modal.getByRole('table',{name:'Quote-side outcome'}).count(),0);
  const timeline=modal.getByRole('table',{name:'Decision and quote timeline'});
  await timeline.waitFor();
  const marker=(kind,table=timeline)=>table.locator('[data-marker="'+kind+'"]');
  await modal.getByText('Stop loss: not modeled.',{exact:true}).waitFor();
  assert.equal(await timeline.getByText('Hidden until reveal',{exact:true}).count(),4);
  assert.equal(await marker('issue').count(),2);
  assert.equal(await marker('horizon').count(),2);
  assert.equal(await marker('entry').count(),0);
  assert.equal(await marker('exit').count(),0);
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
  const issueFile=join(profile,'monument-decision-'+frozen+'.json');
  const registrationFile=join(profile,'synthetic-registration.json');
  const planFile=join(profile,'synthetic-plan.json');
  const journalFile=join(profile,'synthetic-rehearsal.sqlite');
  const intent='verified-browser-fixture';
  const journal=(action,...args)=>execFileSync(python,['-B','-m','monument.paper_rehearsal_journal',
    action,'--db',journalFile,'--intent',intent,...args],
    {cwd:engineDir,timeout:40_000,windowsHide:true});
  const rehearsal=(...args)=>execFileSync(python,['-B','-m','monument.paper_rehearsal',...args],
    {cwd:engineDir,timeout:40_000,windowsHide:true});
  const ce=issue.issue.legs.find(x=>x.side==='CE');
  assert.ok(ce.quote && !ce.reasons.length);
  const limit=(ce.quote.ask+10).toFixed(2); // Declared synthetic fixture limit, not a live order.
  await writeFile(registrationFile,rehearsal('register',issueFile,'--side','CE','--cash-paise',
    '10000000','--risk-paise','10000000','--limit-inr',limit),{flag:'wx'});
  await writeFile(planFile,rehearsal('plan-drill',registrationFile,issueFile,'--scenario',
    'exit_bid_recovers'),{flag:'wx'});
  const registered=JSON.parse(journal('register',planFile));
  assert.equal(registered.body.status,'entry_pending');
  await modal.getByRole('button',{name:'Reveal synthetic outcome'}).click();
  const outcomes=modal.getByRole('table',{name:'Quote-side outcome'});
  await outcomes.waitFor();
  const revealed=decisionId();
  assert.match(revealed,/^[a-f0-9]{64}$/);
  assert.notEqual(revealed,frozen);
  const review=await download(revealed);
  assert.deepEqual(issue.issue,review.issue);
  assert.equal(review.review.issue_id,frozen);
  assert.ok(review.review.outcomes.every(x=>x.status==='matured'));
  const reviewFile=join(profile,'monument-decision-'+revealed+'.json');
  const entered=JSON.parse(journal('advance','--stage','entry',reviewFile));
  assert.equal(entered.body.status,'exit_pending');
  assert.equal(entered.body.events.length,1);
  const closed=journal('advance','--stage','exit',reviewFile);
  const final=JSON.parse(closed);
  assert.equal(final.body.status,'closed');
  assert.equal(final.body.events.length,2);
  assert.equal(final.body.execution,'disabled');
  const usedExit=final.body.receipts.find(q=>q.sequence===final.body.events[1].quote_sequence);
  const missingBid=final.body.receipts.find(q=>q.window==='exit' && q.fault==='exit_bid_lost');
  assert.ok(missingBid && !missingBid.passes_book_checks);
  assert.ok(usedExit?.passes_book_checks && Date.parse(usedExit.source_received)>Date.parse(missingBid.source_received));
  assert.deepEqual(journal('advance','--stage','exit',reviewFile),closed);
  const bundle=join(profile,'synthetic-rehearsal.json');
  const journalExport=journal('export');
  const recordedEntry=JSON.parse(journalExport).body.steps[1];
  assert.equal(recordedEntry.evidence.review.outcomes[0].exit,null);
  assert.ok(recordedEntry.evidence.review.receipts.flat().every(quote=>
    Date.parse(quote.received)<=Date.parse(entered.body.cutoff)));
  await writeFile(bundle,journalExport,{flag:'wx'});
  const readback=execFileSync(python,['-B','-m','monument.paper_rehearsal_journal','verify',bundle],
    {cwd:engineDir,timeout:40_000,windowsHide:true});
  const verified=JSON.parse(readback);
  assert.equal(verified.latest_checkpoint,final.id);
  assert.equal(verified.verified,true);
  assert.equal(verified.execution,'disabled');
  async function verifyMarkers(){
    const rows=timeline.locator('tbody tr');
    for(const [i,leg] of review.review.outcomes.entries()){
      const row=rows.nth(i);
      const times=kind=>marker(kind,row).locator('time').evaluateAll(xs=>xs.map(el=>el.dateTime));
      assert.deepEqual(await times('issue'),[issue.issue.cutoff]);
      assert.deepEqual(await times('horizon'),[issue.issue.horizon]);
      assert.deepEqual(await times('entry'),[leg.entry.event,leg.entry.received]);
      assert.deepEqual(await times('exit'),[leg.exit.event,leg.exit.received]);
    }
  }
  await verifyMarkers();
  const restored=page.waitForResponse(r=>new URL(r.url()).pathname===route+'/'+revealed&&r.request().method()==='GET');
  await page.reload();
  assert.equal((await restored).status(),200);
  await outcomes.waitFor();
  assert.equal(decisionId(),revealed);
  assert.deepEqual(await download(revealed),review);
  await verifyMarkers();
  await modal.getByRole('button',{name:'Close decision replay'}).click();
  await modal.waitFor({state:'hidden'});
  assert.equal(decisionId(),null);
  await chart.getByRole('button',{name:'Restart replay'}).click();
  await chart.getByRole('img',{name:/· 1 closed bars$/}).nth(1).waitFor();
  await chart.getByRole('button',{name:title,exact:true}).click();
  await marker('issue').first().waitFor();
  assert.ok((await marker('issue').allTextContents()).every(text=>text.includes('Blocked at issue')));
  await modal.getByRole('button',{name:'Reveal synthetic outcome'}).click();
  await outcomes.waitFor();
  assert.equal(await marker('entry').count(),0);
  assert.equal(await marker('exit').count(),0);
  assert.equal(await timeline.getByText('No entry to price',{exact:true}).count(),2);
  await modal.getByRole('button',{name:'Close decision replay',exact:true}).click();
  await chart.getByRole('button',{name:'Close charts',exact:true}).click();

  // Reopen the actual CLI export in the browser and inspect only verified ledger facts.
  await page.getByRole('button',{name:'Rehearsal ledger',exact:true}).click();
  const viewer=page.getByRole('dialog',{name:'Rehearsal ledger',exact:true});
  const verifyRoute='/integrations/engine/api/research/monument/rehearsal/verify';
  const chooser=viewer.getByLabel('Journal JSON',{exact:true});
  const localProof=page.waitForResponse(r=>new URL(r.url()).pathname===verifyRoute&&r.request().method()==='POST');
  await chooser.setInputFiles(bundle);
  assert.equal((await localProof).status(),200);
  await viewer.getByText('Verified by the local synthetic replay and accounting checks.',{exact:true}).waitFor();
  const events=viewer.getByRole('table',{name:'Ledger-backed simulated events',exact:true});
  assert.equal(await viewer.locator('[data-rehearsal-status=closed]').count(),1);
  assert.deepEqual(await events.locator('tbody time').evaluateAll(nodes=>nodes.map(node=>node.dateTime)),
    final.body.events.map(e=>e.clock));
  await viewer.getByRole('button',{name:'Entry window',exact:true}).click();
  assert.equal(await viewer.locator('[data-rehearsal-status=exit_pending]').count(),1);
  assert.equal(await events.locator('[data-ledger-event=paper-entry]').count(),1);
  assert.equal(await events.locator('[data-ledger-event=paper-exit]').count(),0);
  await viewer.getByRole('button',{name:'Frozen issue',exact:true}).click();
  assert.equal(await viewer.locator('[data-rehearsal-status=entry_pending]').count(),1);
  await viewer.getByText('No simulated fills recorded through this cutoff.',{exact:true}).waitFor();
  assert.equal(await events.count(),0);
  await chooser.setInputFiles({name:'unverified.json',mimeType:'application/json',buffer:Buffer.from('{"id":"wrong"}')});
  await viewer.getByRole('alert').getByText('Couldn’t verify this journal.',{exact:false}).waitFor();
  assert.equal(await events.count(),0);
  await viewer.getByRole('button',{name:'Close rehearsal ledger',exact:true}).click();
  await viewer.waitFor({state:'hidden'});
  const verifyPost=(body,origin=app.origin)=>fetch(app.origin+verifyRoute,{method:'POST',body,
    headers:{Origin:origin,'Content-Type':'application/json'}});
  assert.equal((await verifyPost('x'.repeat(512001))).status,413);
  assert.equal((await verifyPost('{}','https://example.invalid')).status,403);
  assert.equal((await fetch(app.origin+verifyRoute)).status,404);
  const post=(path,body,origin=app.origin)=>fetch(app.origin+route+path,{method:'POST',
    headers:{Origin:origin,'Content-Type':'application/json'},body:JSON.stringify(body)});
  assert.equal((await post('',{extra:'x'.repeat(1024)})).status,413);
  assert.equal((await post('',{},'https://example.invalid')).status,403);
  assert.equal((await post('/'+frozen+'/orders',{})).status,404);
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({verified:true,build:app.build,issue:frozen,review:revealed,outcomes:2,
    exportAndReload:true,offlinePaperRestartAndVerify:true,browserRehearsalEvidenceViewer:true,typedMarkersAndBlockedIssue:true,signal:'NO SIGNAL',execution:'disabled'}));
} finally {
  await browser?.close();
  await app.close();
}
