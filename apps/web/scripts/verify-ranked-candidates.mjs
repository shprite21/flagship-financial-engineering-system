// Verify the ranked view and actual local research service through the production browser.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {openPreview} from './serve-built.mjs';

const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE||'playwright');
const {app,profile}=await openPreview();
const route='/integrations/engine/api/research/monument/candidate-rank';
let browser;
try {
  browser=await chromium.launch(process.env.Q_E2E_BROWSER_EXECUTABLE
    ?{executablePath:process.env.Q_E2E_BROWSER_EXECUTABLE}
    :{channel:process.env.Q_E2E_BROWSER_CHANNEL||'msedge'});
  const context=await browser.newContext({viewport:{width:1440,height:900}});
  await context.route('**/*',r=>new URL(r.request().url()).origin===app.origin?r.continue():r.abort());
  const page=await context.newPage();
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const chart=page.getByRole('dialog',{name:'Linked charts',exact:true});
  const decision=page.getByRole('dialog',{name:'CE / PE decision replay',exact:true});
  const ranking=decision.getByRole('region',{name:'Ranked alternatives',exact:true});
  const table=ranking.getByRole('table',{name:'Ranked CE PE alternatives',exact:true});
  const inspector=ranking.getByRole('region',{name:'Contract quote evidence',exact:true});
  const references=inspector.getByRole('region',{name:'Frozen quote input',exact:true});
  const receipts=inspector.getByRole('table',{name:'Recorded quote receipts',exact:true});
  const inspect=contract=>table.getByRole('button',{name:'Inspect '+contract,exact:true}).click();
  const inspected=()=>new URL(page.url()).searchParams.get('rankedContract');
  const times=locator=>locator.locator('time').evaluateAll(xs=>xs.map(e=>e.dateTime));
  const candidateRows=()=>table.locator('tbody tr');
  const rankID=()=>new URL(page.url()).searchParams.get('candidateRank');
  const openDecision=()=>chart.getByRole('button',{name:'CE / PE decision replay',exact:true}).click();
  const openRanking=()=>decision.getByRole('button',{name:'Compare ranked alternatives',exact:true}).click();
  const rankResponse=(method,path)=>page.waitForResponse(r=>new URL(r.url()).pathname===route+path&&
    r.request().method()===method);

  async function download(id){
    const saving=page.waitForEvent('download');
    await ranking.getByRole('link',{name:'Export ranked evidence',exact:true}).click();
    const d=await saving;
    const name='monument-candidate-rank-'+id+'.json';
    assert.equal(d.suggestedFilename(),name);
    const target=join(profile,name);
    await d.saveAs(target);
    return JSON.parse(await readFile(target,'utf8'));
  }
  async function checkRows(pack){
    const {book}=pack;
    assert.equal(await candidateRows().count(),book.candidates.length+1);
    assert.equal(await candidateRows().first().getAttribute('data-alternative'),'no-trade');
    assert.equal(await candidateRows().first().getAttribute('data-selected'),String(book.selected_contract===null));
    const seen=await candidateRows().evaluateAll(rows=>rows.slice(1).map(r=>[
      r.getAttribute('data-alternative'),r.getAttribute('data-rank'),r.textContent,
    ]));
    const sorted=[...book.candidates].sort((a,b)=>(a.illustrative_rank??13)-(b.illustrative_rank??13));
    assert.deepEqual(seen.map(r=>[r[0],r[1]]),sorted.map(c=>[c.contract,c.illustrative_rank===null?null:String(c.illustrative_rank)]));
    for(const [i,c] of sorted.entries()){
      assert.ok(seen[i][2].includes(c.expiry.slice(0,10)));
      assert.ok(seen[i][2].includes(c.reasons.length?'Rejected':'Passed synthetic checks'));
    }
  }

  await page.goto(app.origin+'/monument');
  await page.getByText('Analysis ready',{exact:true}).first().waitFor();
  await page.getByRole('button',{name:'Replay charts',exact:true}).click();
  await chart.getByRole('img',{name:/· 30 closed bars$/}).nth(1).waitFor();
  await openDecision();
  const created=rankResponse('POST','');
  await openRanking();
  assert.ok((await created).ok());
  await table.waitFor();
  await ranking.getByText('Synthetic research only · NO SIGNAL · Execution disabled',{exact:true}).waitFor();
  const issue=rankID();
  assert.match(issue,/^[a-f0-9]{64}$/);
  const frozen=await download(issue);
  assert.equal(frozen.id,issue);
  assert.equal(frozen.review,null);
  assert.deepEqual(new Set(frozen.book.candidates.map(c=>c.cycle)),new Set(['weekly','monthly']));
  assert.equal(frozen.book.candidates.length,12);
  assert.equal(await table.getByRole('columnheader',{name:'Quote-side result'}).count(),0);
  await checkRows(frozen);
  const inspectedContract=frozen.book.pairs[0].contracts[0];
  const frozenQuote=frozen.book.pairs[0].issue.legs[0].quote;
  await inspect(inspectedContract);
  await inspector.waitFor();
  assert.equal(inspected(),inspectedContract);
  assert.deepEqual(await times(references.locator('dd')),[frozenQuote.event,frozenQuote.received]);
  assert.equal(await inspector.getByRole('list',{name:'Six stressed scenarios',exact:true}).locator('li').count(),6);
  assert.equal(await receipts.count(),0);
  await inspector.getByText('Outcomes and later receipts stay hidden until the ranked review is revealed.',{exact:true}).waitFor();

  const revealed=rankResponse('POST','/'+issue+'/review');
  await ranking.getByRole('button',{name:'Reveal ranked quote outcomes',exact:true}).click();
  assert.ok((await revealed).ok());
  await table.getByRole('columnheader',{name:'Quote-side result'}).waitFor();
  const review=rankID();
  assert.notEqual(review,issue);
  const outcome=await download(review);
  assert.deepEqual(outcome.book,frozen.book);
  assert.equal(outcome.review.issue_id,issue);
  assert.equal(outcome.review.no_trade_net_inr,0);
  await checkRows(outcome);
  const pair=outcome.review.pairs[0];
  const scored=pair.outcomes[0];
  assert.equal(scored.status,'matured');
  async function checkQuoteEvidence(){
    assert.equal(inspected(),inspectedContract);
    await receipts.waitFor();
    const rows=receipts.locator('tbody tr');
    const ordered=[...pair.receipts[0]].sort((a,b)=>Date.parse(a.received)-Date.parse(b.received)||a.sequence-b.sequence);
    assert.equal(await rows.count(),ordered.length);
    for(const [i,q] of ordered.entries()){
      const row=rows.nth(i);
      assert.equal(await row.getAttribute('data-sequence'),String(q.sequence));
      assert.deepEqual(await times(row),[q.event,q.received]);
      const used=q.sequence===scored.entry.sequence?'Entry ask used for pricing':
        q.sequence===scored.exit.sequence?'Exit bid used for pricing':'Observed only';
      await row.getByText(used,{exact:true}).waitFor();
    }
    assert.equal(await receipts.getByText('Entry ask used for pricing',{exact:true}).count(),1);
    assert.equal(await receipts.getByText('Exit bid used for pricing',{exact:true}).count(),1);
  }
  await checkQuoteEvidence();
  const reviewedUrl=page.url();
  const restored=rankResponse('GET','/'+review);
  await page.reload();
  assert.ok((await restored).ok());
  await table.getByRole('columnheader',{name:'Quote-side result'}).waitFor();
  assert.equal(rankID(),review);
  await checkRows(outcome);
  assert.deepEqual(await download(review),outcome);
  await checkQuoteEvidence();
  await inspector.getByRole('button',{name:'Close contract quote evidence',exact:true}).click();
  await inspector.waitFor({state:'hidden'});
  assert.equal(inspected(),null);

  await decision.getByRole('button',{name:'Hide ranked alternatives',exact:true}).click();
  await ranking.waitFor({state:'hidden'});
  assert.equal(rankID(),null);
  await decision.getByRole('button',{name:'Close decision replay',exact:true}).click();
  await chart.getByRole('button',{name:'Restart replay',exact:true}).click();
  await chart.getByRole('img',{name:/· 1 closed bars$/}).nth(1).waitFor();
  await openDecision();
  await openRanking();
  await table.waitFor();
  assert.equal(await candidateRows().first().getAttribute('data-selected'),'true');
  assert.equal(await table.locator('[data-rank]').count(),0);
  assert.equal(await table.getByText('Rejected',{exact:true}).count(),12);
  const warmup=await download(rankID());
  await inspect(warmup.book.pairs[0].contracts[0]);
  await inspector.waitFor();
  await inspector.getByText('No stress values were produced for this candidate.',{exact:true}).waitFor();
  await ranking.getByRole('button',{name:'Reveal ranked quote outcomes',exact:true}).click();
  await table.getByRole('columnheader',{name:'Quote-side result'}).waitFor();
  await receipts.waitFor();
  assert.ok(await receipts.getByText('Observed only',{exact:true}).count()>0);
  assert.equal(await receipts.getByText(/used for pricing/).count(),0);
  await decision.getByRole('button',{name:'Close decision replay',exact:true}).click();
  assert.equal(rankID(),null);
  assert.equal(inspected(),null);

  const refused=await fetch(app.origin+route+'/'+issue+'/orders',{
    method:'POST',headers:{Origin:app.origin,'Content-Type':'application/json'},body:'{}',
  });
  assert.equal(refused.status,404);

  // A claimed pricing quote must exactly match a received observation in the same review.
  const altered=structuredClone(outcome);
  altered.review.pairs[0].outcomes[0].entry.sequence+=1_000_000;
  await page.route(app.origin+route+'/'+review,r=>r.fulfill({json:altered}),{times:1});
  await page.goto(reviewedUrl);
  await ranking.getByRole('alert').getByText('Couldn’t open ranked alternatives.').waitFor();
  assert.equal(await inspector.count(),0);
  assert.equal(await receipts.count(),0);
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({verified:true,build:app.build,issue,review,alternatives:12,ranked:frozen.book.candidates.filter(c=>c.illustrative_rank!==null).length,
    rejectedWarmup:12,exportAndRestore:true,contractQuoteTrace:true,tamperedReceiptRejected:true,signal:'NO SIGNAL',execution:'disabled'}));
} finally {
  await browser?.close();
  await app.close();
}
