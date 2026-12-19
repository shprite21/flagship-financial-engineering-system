// Isolated browser -> gateway -> Python -> immutable export -> independent replay.
import assert from 'node:assert/strict';
import {spawn,execFileSync} from 'node:child_process';
import {once} from 'node:events';
import {mkdir,mkdtemp,readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {createServer} from 'node:net';
import path from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {fileURLToPath} from 'node:url';

const web=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..'),root=path.resolve(web,'../..');
const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE||'playwright');
const base=path.join(root,'outputs/verification');
await mkdir(base,{recursive:true});
const output=await mkdtemp(path.join(base,'learning-'));
const screenshots=path.join(output,'screenshots');
await mkdir(screenshots,{recursive:true});
for(const key of Object.keys(process.env)){
  if(/GROWW|ANGEL|SMARTAPI|IBKR|ALPACA|MASSIVE|TOKEN|API_KEY|API_SECRET|PASSWORD/i.test(key))delete process.env[key];
}
Object.assign(process.env,{Q_ENGINE_PYTHON:process.env.Q_ENGINE_PYTHON||path.join(root,'apps/engine/.venv/Scripts/python.exe'),
  Q_PERSONAL_DATA:path.join(output,'personal'),Q_FLAGSHIP_DATA:path.join(output,'engine'),Q_PAPER_DATA:path.join(output,'paper'),
  CLOUDFLARE_CF_FETCH_ENABLED:'false',WRANGLER_SEND_METRICS:'false'});
const probe=createServer().listen(0,'127.0.0.1');await once(probe,'listening');
const port=probe.address().port;await new Promise(resolve=>probe.close(resolve));
process.env.Q21_WEB_PORT=String(port);
const {createGateway}=await import('../../gateway/server.mjs');
const {MarketDataService}=await import('../../gateway/market-data.mjs');
const {EngineBridge}=await import('../../gateway/engine.mjs');
const engine=new EngineBridge(), market=new MarketDataService({root:path.join(output,'market'),request:async()=>{throw Error('Market requests disabled during scenario acceptance');}});
const gateway=createGateway({engine,market,codex:{stop(){}}}).listen(0,'127.0.0.1');
await once(gateway,'listening');
process.env.Q21_GATEWAY_PORT=String(gateway.address().port);
const origin='http://127.0.0.1:'+port;
const site=spawn(process.execPath,[path.join(web,'node_modules/vinext/dist/cli.js'),'dev','--port',String(port)],{cwd:web,windowsHide:true,stdio:['ignore','pipe','pipe']});
let diagnostics='',browser,page;
for(const stream of [site.stdout,site.stderr])stream.on('data',b=>diagnostics=(diagnostics+b).slice(-4000));
async function verify(){
  let ready=false;
  for(let i=0;i<120&&!ready;i++){
    if(site.exitCode!==null)throw Error(diagnostics);
    try{ready=(await fetch(origin,{signal:AbortSignal.timeout(2500)})).ok;}catch{}
    if(!ready)await delay(500);
  }
  assert.ok(ready,'Vite failed readiness');
  browser=await chromium.launch(process.env.Q_E2E_BROWSER_EXECUTABLE
    ?{executablePath:process.env.Q_E2E_BROWSER_EXECUTABLE,headless:true}
    :{channel:process.env.Q_E2E_BROWSER_CHANNEL||'msedge',headless:true});
  page=await browser.newPage({viewport:{width:1440,height:1024}});
  page.setDefaultTimeout(45000);
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  const button=name=>page.getByRole('button',{name,exact:true});
  const shot=name=>page.screenshot({path:path.join(screenshots,name+'.png'),animations:'disabled'});
  if(process.argv.includes('--dynamic-only')){
    await page.goto(origin+'/?page=Learning%20lab',{waitUntil:'commit'});
    await button('Study dynamic replication').click();
    await page.getByRole('heading',{name:'Dynamic replication',exact:true}).waitFor();
    const predict='More trades may reduce RMSE before costs, but raise hedge costs.';
    await page.getByLabel('Prediction before you run').fill(predict);
    await page.route('**/actions/dynamic-replication-lab',r=>r.fulfill({status:503,json:{detail:'Injected engine outage'}}));
    await button('Run hedge experiment').click();
    await page.getByRole('alert').filter({hasText:'Injected engine outage'}).waitFor();
    await page.unroute('**/actions/dynamic-replication-lab');
    await button('Run hedge experiment').click();
    await page.getByText('Saved computation loaded',{exact:true}).waitFor();
    const table=page.getByRole('table',{name:'Terminal errors and stock hedge costs per unit'});
    assert.equal(await table.locator('tbody tr').count(),4);
    await page.getByText('Model limits and source',{exact:true}).click();
    const link=page.getByRole('link',{name:'Download replayable hedge result'});
    const url=new URL(await link.getAttribute('href'),origin);
    const response=await page.request.get(url.href);
    assert.equal(response.status(),200);
    const bytes=await response.body(), record=JSON.parse(bytes);
    assert.equal(record.action,'dynamic-replication-lab');
    assert.equal(record.execution_authorized,false);
    assert.equal(record.market_validation,false);
    assert.equal(record.configuration.hedge_cost_bps,10);
    const cadence=record.results['Discrete hedge'].cadence;
    assert.deepEqual(cadence.map(r=>r.hedges_before_expiry),[1,4,16,64]);
    assert.ok(cadence.at(-1).no_cost_rmse<cadence[0].no_cost_rmse);
    assert.ok(cadence.at(-1).mean_drag_at_expiry>cadence[0].mean_drag_at_expiry);
    const file=path.join(output,'dynamic-replication.json');
    await writeFile(file,bytes);
    const replay=JSON.parse(execFileSync(process.env.Q_ENGINE_PYTHON,['-B','-m','qresearch.replay',file],
      {cwd:path.join(root,'apps/engine'),windowsHide:true,encoding:'utf8'}));
    assert.equal(replay.exact,true);
    await page.getByLabel('Shares Δ').fill('0');
    await page.getByLabel('Starting cash B').fill('0');
    await button('Check hedge answer').click();
    await page.getByText(/At least one answer differs/).waitFor();
    await button('Show hint').click();
    await page.getByLabel('Shares Δ').fill('0.375');
    await page.getByLabel('Starting cash B').fill((-30*Math.exp(-.05)).toFixed(4));
    await button('Check hedge answer').click();
    await page.getByText(/Both answers agree/).waitFor();
    const note='The 64-node hedge had higher cost than opening and holding the hedge.';
    await page.getByLabel('Observation').fill(note);
    await button('Save observation').click();
    await page.getByText(note,{exact:true}).waitFor();
    const first=await page.getByLabel('Open saved experiment').inputValue();
    await page.getByLabel('Scenario preset').selectOption('mismatch');
    await page.getByText(/Inputs changed/).waitFor();
    await button('Run hedge experiment').click();
    await page.getByText('Saved computation loaded',{exact:true}).waitFor();
    assert.notEqual(await page.getByLabel('Open saved experiment').inputValue(),first);
    await page.reload({waitUntil:'commit'});
    await button('Study dynamic replication').click();
    await page.getByText('Saved computation loaded',{exact:true}).waitFor();
    await page.getByLabel('Open saved experiment').selectOption(first);
    await page.getByText(note,{exact:true}).waitFor();
    await page.getByText('Model limits and source',{exact:true}).click();
    assert.equal(await page.getByRole('link',{name:'Download replayable hedge result'}).getAttribute('href'),url.pathname);
    const downloadEvent=page.waitForEvent('download');
    await button('Export dynamic replication notebook').click();
    const journal=JSON.parse(await readFile(await (await downloadEvent).path(),'utf8'));
    assert.equal(journal.schema,'dynamic-replication-v1');
    assert.equal(journal.runs.length,2);
    assert.equal(journal.runs.find(r=>r.id===first).prediction,predict);
    assert.deepEqual(journal.attempts.map(r=>[r.correct,r.hint,r.solutionVisible]),[[true,true,false],[false,false,false]]);
    assert.equal(journal.notes[0].text,note);
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await shot('dynamic-replication-mobile');
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({output,replay,paths:record.configuration.paths,cadence,desktopAndMobile:true,errors}));
    return;
  }

  await page.goto(origin,{waitUntil:'commit'});await page.getByText('Reference experiment',{exact:true}).waitFor();
  await page.locator('.recharts-line-curve').first().waitFor();
  await page.screenshot({path:path.join(screenshots,'experiment.png'),animations:'disabled'});
  await button('Study hidden Markov forecasts').click();
  const hmmLesson=page.getByRole('region',{name:'HMM forecast exercise'});
  const history=JSON.parse(await readFile(path.join(web,'lib/flagship/hmm-forecast-reference.json'),'utf8'));
  assert.equal(await hmmLesson.getByLabel('Forecast origin').locator('option').count(),4);
  const historicalChecks=[];
  for(const [index,width] of [[1,1440],[2,390]]){
    await page.setViewportSize({width,height:900});
    const row=history.scores[index];
    await hmmLesson.getByLabel('Forecast origin').selectOption(String(index));
    const fit=history.fits.find(f=>f.fit===row.fit), state=history.origins.find(s=>s.date===row.origin_date);
    const states=Object.entries(fit.state_labels), trend=Number(states.find(([,s])=>s==='trend')[0]);
    const probability=states.reduce((sum,[i,s])=>sum+state[s]*fit.transition[Number(i)][trend],0);
    await hmmLesson.getByLabel('Next trend probability').fill(probability.toFixed(4));
    await button('Check forecast').click();
    await hmmLesson.getByText(/Correct forecast.*no in-panel guidance/).waitFor();
    await hmmLesson.getByText('Compare the two downside forecasts',{exact:true}).click();
    await hmmLesson.getByText(new RegExp('On '+row.date)).waitFor();
    const cells=hmmLesson.getByRole('row',{name:/^HMM /}).getByRole('cell');
    assert.ok(Math.abs(Number(await cells.last().innerText())-(row.probability-row.negative_return)**2)<1e-8);
    assert.ok(await hmmLesson.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    for(const [i,table] of (await hmmLesson.getByRole('table').all()).entries()){
      await table.scrollIntoViewIfNeeded();
      assert.ok(await table.evaluate(el=>el.getBoundingClientRect().right<=innerWidth+1));
      await table.screenshot({path:path.join(screenshots,`historical-forecast-${width}-table-${i+1}.png`)});
    }
    historicalChecks.push({width,origin:row.origin_date,fit_end:fit.last_date,outcome:row.date,next_trend:probability,hmm_brier:row.hmm_brier});
  }
  await page.reload({waitUntil:'commit'});
  await button('Study hidden Markov forecasts').click();
  await hmmLesson.getByLabel('Forecast origin').selectOption('2');
  await hmmLesson.getByText(/Correct forecast.*no in-panel guidance.*1 recorded/).waitFor();
  await writeFile(path.join(output,'historical-forecasts.json'),JSON.stringify({reference:history.id,checks:historicalChecks,
    study_observations:history.metrics.scored_observations,browser:browser.version(),restored_after_reload:true},null,2));
  if(process.argv.includes('--forecast-only')){
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({output,reference:history.id,checked_origins:historicalChecks.length,errors}));
    return;
  }
  await button('Return to put–call parity').click();
  await button('Study bond bootstrapping').click();
  await page.setViewportSize({width:390,height:844});
  await button('Load 31 Dec 2025 Treasury curve').click();
  const archived=JSON.parse(await readFile(path.join(root,'research/allocation/figures/validation.json'),'utf8')).treasury;
  const rates=(await page.getByLabel('Annual par rates in percent').inputValue()).split(',').map(Number);
  assert.equal(rates.length,archived.nodes.length);
  rates.forEach((rate,i)=>assert.ok(Math.abs(rate/100-archived.nodes[i].par_rate)<1e-12));
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.getByLabel('Six-month discount factor').fill('0.9756');await button('Check discount factor').click();
  await page.getByText('Correct. Multiplying the payment by this factor recovers its price.').waitFor();
  await shot('curve-exercise-mobile');
  await button('Return to put–call parity').click();
  await page.setViewportSize({width:1440,height:1024});
  await page.getByLabel('Scenario preset').selectOption('vol');
  await page.getByLabel('Your prediction').fill('Both premiums rise and their spread stays fixed.');
  await button('Run experiment').click();
  await page.getByText('Saved computation loaded',{exact:true}).waitFor();
  await page.getByText('Inspect implementation and provenance',{exact:true}).click();
  const link=page.getByRole('link',{name:'Download replayable result'});
  const response=await page.request.get(new URL(await link.getAttribute('href'),origin).href);
  assert.equal(response.status(),200);
  const bytes=await response.body(), record=JSON.parse(bytes.toString());
  assert.equal(record.configuration.volatility,.4);
  assert.ok(record.results.Replication.metrics.parity_pass);
  const file=path.join(output,'replication.json');await writeFile(file,bytes);
  const replay=JSON.parse(execFileSync(process.env.Q_ENGINE_PYTHON,['-m','qresearch.replay',file],{cwd:path.join(root,'apps/engine'),windowsHide:true,encoding:'utf8'}));
  assert.equal(replay.exact,true);
  const reportEvent=page.waitForEvent('download');
  await button('Download study report').click();
  const report=await readFile(await (await reportEvent).path(),'utf8');
  assert.ok(report.includes('Both premiums rise') && report.includes(record.results.Replication.metrics.call.toString()));
  await page.getByText('Compare analytical and numerical prices',{exact:true}).click();
  await button('Run pricing comparison').click();
  await page.getByRole('heading',{name:'Pricing comparison result'}).waitFor();
  await button('Steps').click();await button('Steps').click();
  assert.equal(await page.locator('.scientific-grid:visible tbody tr').first().locator('th').innerText(),'128');
  const csvEvent=page.waitForEvent('download');await button('Export table CSV').click();
  const csv=await readFile(await (await csvEvent).path(),'utf8');
  assert.ok(csv.split('\r\n')[1].startsWith('128,'));
  await button('Steps').click();
  const numerical=await page.getByRole('link',{name:'Download pricing comparison'}).getAttribute('href');
  const numericalBytes=await (await page.request.get(new URL(numerical,origin).href)).body();
  const numericalRecord=JSON.parse(numericalBytes.toString());
  assert.equal(numericalRecord.configuration.volatility,.4);
  assert.equal(numericalRecord.results.Convergence.metrics.price,record.results.Replication.metrics.call);
  const numericalFile=path.join(output,'methods.json');await writeFile(numericalFile,numericalBytes);
  assert.ok(JSON.parse(execFileSync(process.env.Q_ENGINE_PYTHON,['-m','qresearch.replay',numericalFile],{cwd:path.join(root,'apps/engine'),windowsHide:true,encoding:'utf8'})).exact);
  await page.getByRole('heading',{name:'Price one leg independently'}).evaluate(e=>e.scrollIntoView({block:'start'}));
  await shot('pricing-methods');
  await page.getByText('Compare analytical and numerical prices',{exact:true}).click();
  await page.getByText('Benchmark Monte Carlo pricing',{exact:true}).click();
  await page.getByLabel('Payoff budgets').fill('10000,2');
  await button('Run live benchmark').click();
  await page.getByRole('alert').filter({hasText:'increasing'}).waitFor();
  await page.getByLabel('Payoff budgets').fill('10000,100000');
  if(process.env.Q_VERIFY_MC_CUDA==='1')await page.getByLabel('Benchmark backends').selectOption('both');
  await button('Run live benchmark').click();
  await page.getByRole('heading',{name:'Measured benchmark result'}).waitFor();
  const mcUrl=await page.getByRole('link',{name:'Download benchmark result'}).getAttribute('href');
  const mcBytes=await (await page.request.get(new URL(mcUrl,origin).href)).body();
  const mc=JSON.parse(mcBytes),mcFile=path.join(output,'mc-benchmark.json');
  assert.equal(mc.configuration.volatility,.4);
  if(process.env.Q_VERIFY_MC_CUDA==='1')assert.ok(mc.native.device);
  await writeFile(mcFile,mcBytes);
  assert.ok(JSON.parse(execFileSync(process.env.Q_ENGINE_PYTHON,['-m','qresearch.replay',mcFile],{cwd:path.join(root,'apps/engine'),encoding:'utf8',windowsHide:true})).numerical_results_exact);
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await shot('mc-benchmark-mobile');
  await page.setViewportSize({width:1440,height:1024});
  await page.getByText('Benchmark Monte Carlo pricing',{exact:true}).click();
  await button('At expiry').click();await page.getByText('Inspect 5 chart observations').click();
  await page.getByLabel('Interpret this result').fill('The premium spread was preserved in the volatility shock.');
  await button('Save observation').click();
  await page.locator('.learn-details summary').last().click();
  await page.getByText('The premium spread was preserved in the volatility shock.',{exact:true}).waitFor();
  await page.locator('.main-workspace').evaluate(e=>e.scrollTop=0);await shot('notebook');
  await button('Theory').click();await button('Graduate').click();
  await page.getByText('Price the replicating portfolios',{exact:true}).click();
  assert.ok(await page.locator('math:visible').count()>=2);
  await page.locator('.main-workspace').evaluate(e=>e.scrollTop=0);await shot('derivation');
  await button('Practice').click();await page.getByLabel('Your answer').fill('83');await button('Check answer').click();
  await page.getByText('Review the cash flows',{exact:true}).waitFor();await button('Show a hint').click();
  await page.getByLabel('Your answer').fill('100');await button('Check answer').click();
  await page.getByRole('status').filter({hasText:'Correct'}).waitFor();
  await page.getByLabel('Your program output').fill('0,100,100\n50,100,100\n100,100,100\n150,150,150\n200,200,200');
  await button('Check implementation output').click();
  await page.getByText('Both submitted portfolios match the independent expiry ledger at every test spot.').waitFor();
  await page.locator('.main-workspace').evaluate(e=>e.scrollTop=0);await shot('practice');
  await page.reload({waitUntil:'commit'});await button('Practice').click();
  assert.equal(await page.locator('.learn-grid-scroll tbody tr:visible').count(),2);
  await page.getByText('Submitted ledgers (1)').waitFor();
  await button('Notebook').click();await page.locator('.learn-details summary:visible').click();await button('Open saved job').click();
  await page.getByText('Saved computation loaded',{exact:true}).waitFor();
  await page.route('**/actions/replication-lab',r=>r.fulfill({status:503,json:{detail:'Engine offline for acceptance test'}}));
  await button('Run experiment').click();await page.getByRole('alert').filter({hasText:'Engine offline'}).waitFor();
  await page.unroute('**/actions/replication-lab');
  await page.getByLabel('Scenario preset').selectOption('expiry');
  await button('Run experiment').click();await page.getByText('Saved computation loaded',{exact:true}).waitFor();
  assert.ok(await page.getByRole('cell',{name:'Undefined',exact:true}).count()>=3);
  await page.setViewportSize({width:390,height:844});await page.reload({waitUntil:'commit'});await button('Theory').waitFor();
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.locator('.main-workspace').evaluate(e=>e.scrollTop=0);await shot('mobile');
  await button('Theory').click();await button('Practice').click();await button('Notebook').click();
  await button('Study bond bootstrapping').click();
  await page.getByLabel('Annual par rates in percent').fill('4,4,4,4,4,4');
  await button('Run curve experiment').click();
  await page.getByRole('heading',{name:'Frozen curve result'}).waitFor();
  const curveLink=await page.getByRole('link',{name:'Download replayable curve'}).getAttribute('href');
  const curveBytes=await (await page.request.get(new URL(curveLink,origin).href)).body();
  const curve=JSON.parse(curveBytes).results.Curve;
  curve.nodes.forEach((row,i)=>{assert.ok(Math.abs(row.discount-1.02**(-i-1))<1e-12);assert.ok(Math.abs(row.par_value-1)<1e-12);});
  assert.ok(curve.metrics.stressed_price<curve.metrics.price);
  const curveFile=path.join(output,'curve.json');await writeFile(curveFile,curveBytes);
  assert.ok(JSON.parse(execFileSync(process.env.Q_ENGINE_PYTHON,['-m','qresearch.replay',curveFile],{cwd:path.join(root,'apps/engine'),encoding:'utf8',windowsHide:true})).exact);
  await page.getByLabel('Six-month discount factor').fill('0.9756');await button('Check discount factor').click();
  await page.getByText('Correct. Multiplying the payment by this factor recovers its price.').waitFor();
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.setViewportSize({width:1440,height:1024});await page.getByRole('heading',{name:'Frozen curve result'}).evaluate(e=>e.scrollIntoView());await shot('bond-curve');
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({output,replay,volatilityShock:record.results.Replication.metrics,screenshots,errors},null,2));
}
try {
  await verify();
} catch(e) {
  console.error(diagnostics,await page?.locator('.learning-lab').innerText({timeout:1000}).catch(()=>''));throw e;
} finally {
  await browser?.close();
  if(site.exitCode===null){const exit=once(site,'exit');site.kill();await exit;}
  if(engine.child){const exit=once(engine.child,'exit');engine.stop();await exit;}
  gateway.closeAllConnections();await new Promise(resolve=>gateway.close(resolve));
}

