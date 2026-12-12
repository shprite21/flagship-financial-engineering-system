// Exercise the actual research workbench and ASGI routes without an external feed or TCP listener.
import assert from 'node:assert/strict';
import {execFileSync, spawn} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdir, mkdtemp, readFile, readdir, writeFile} from 'node:fs/promises';
import {createInterface} from 'node:readline';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {build} from 'esbuild';

const web=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const root=path.resolve(web,'../..'), engine=path.join(root,'apps/engine');
const python=process.env.Q_ENGINE_PYTHON || path.join(engine,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE || 'playwright');
const base=path.join(root,'outputs/verification');
await mkdir(base,{recursive:true});
const output=await mkdtemp(path.join(base,'macro-regime-'));
const cssDir=path.join(web,'dist/client/_next/static/css');
const css=await readFile(path.join(cssDir,(await readdir(cssDir)).find(n=>/^index\..*\.css$/.test(n))),'utf8');
const entry=`import { createRoot } from 'react-dom/client';
import EvidenceWorkspace from './components/flagship/evidence-workspace';
createRoot(document.querySelector('main')).render(<EvidenceWorkspace initial="Advanced research"/>);`;
const bundled=await build({stdin:{contents:entry,resolveDir:web,loader:'tsx'},absWorkingDir:web,
  bundle:true,write:false,jsx:'automatic',define:{'process.env.NODE_ENV':'"production"'},loader:{'.css':'empty'}});
const environment={...process.env,Q_FLAGSHIP_DATA:path.join(output,'research'),
  Q_PAPER_DATA:path.join(output,'paper'),Q_PERSONAL_DATA:path.join(output,'personal'),PYTHONIOENCODING:'utf-8'};
const server=spawn(python,['-u','-m','scripts.workbench_test_transport'],{cwd:engine,env:environment,
  windowsHide:true,stdio:['pipe','pipe','inherit']});
const requests=new Map();
let sequence=0;
createInterface({input:server.stdout}).on('line',line=>{
  const result=JSON.parse(line);
  requests.get(result.id)?.(result);
  requests.delete(result.id);
});
server.on('exit',()=>{
  for(const resolve of requests.values())resolve({status:503,body:'{"detail":"Research test process exited"}'});
  requests.clear();
});
function request(method,path,body=null){
  const id=++sequence;
  return new Promise(resolve=>{
    requests.set(id,resolve);
    server.stdin.write(JSON.stringify({id,method,path,body})+'\n');
  });
}
let browser, page;
const errors=[];
const trace=[];
try {
  browser=await chromium.launch({channel:process.env.Q_E2E_BROWSER_CHANNEL || 'chrome',
    args:['--disable-crash-reporter','--disable-crashpad-for-testing']});
  page=await browser.newPage({viewport:{width:1440,height:960}});
  page.setDefaultTimeout(45000);
  page.on('pageerror',e=>errors.push(e.message));
  page.on('requestfailed',req=>trace.push(req.url()+' '+req.failure()?.errorText));
  await page.route('**/*',async route=>{
    const req=route.request(), url=new URL(req.url());
    trace.push(req.method()+' '+url.pathname);
    if(url.hostname!=='research.example.invalid')return route.abort();
    if(url.pathname==='/')return route.fulfill({contentType:'text/html',body:
      '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/app.css"><main class="main-workspace"></main><script defer src="/app.js"></script></html>'});
    if(url.pathname==='/app.css')return route.fulfill({contentType:'text/css',body:css});
    if(url.pathname==='/app.js')return route.fulfill({contentType:'application/javascript',body:bundled.outputFiles[0].text});
    if(url.pathname.startsWith('/integrations/engine/api/evidence/')){
      const result=await request(req.method(),url.pathname.slice('/integrations/engine'.length)+url.search,req.postData());
      return route.fulfill({status:result.status,contentType:'application/json',body:result.body});
    }
    return route.abort();
  });
  await page.goto('https://research.example.invalid/',{waitUntil:'commit'});
  await page.getByLabel('Research action').selectOption('macro-release-example');
  const run=page.getByRole('button',{name:'Run synthetic monthly release study',exact:true});
  await page.getByLabel('Last decision date').fill('2024-05-16');
  await run.click();
  await page.getByText(/Select observed decision dates/).first().waitFor();
  await page.getByLabel('Last decision date').fill('2024-05-15');
  await run.click();
  const inspector=page.getByRole('region',{name:'Decision inspector'});
  await inspector.waitFor();
  await page.getByLabel('Decision bar').selectOption({label:'2024-02-28'});
  await page.getByLabel('Target risky exposure (%)').fill('80');
  await page.getByRole('button',{name:'Check my allocation'}).click();
  await inspector.getByText(/Review the two vintages/).waitFor();
  await page.getByRole('button',{name:'Show eligibility hint'}).click();
  await page.getByLabel('Target risky exposure (%)').fill('40');
  await page.getByRole('button',{name:'Check my allocation'}).click();
  await inspector.getByText(/Correct allocation.*hint used.*2 attempts/).waitFor();
  const exportPath=new URL(await page.getByRole('link',{name:'Export complete evidence'}).getAttribute('href'),page.url()).pathname;
  const record=await request('GET',exportPath.slice('/integrations/engine'.length));
  assert.equal(record.status,200);
  const artifact=JSON.parse(record.body);
  assert.equal(artifact.results['Sample coverage'].metrics.decision_bars,75);
  const exported=path.join(output,'macro-example.json');
  await writeFile(exported,record.body);
  const replay=JSON.parse(execFileSync(python,['-m','qresearch.replay',exported],{cwd:engine,encoding:'utf8',windowsHide:true}));
  assert.equal(replay.exact,true);
  await inspector.scrollIntoViewIfNeeded();
  await inspector.screenshot({path:path.join(output,'desktop.png')});
  await page.setViewportSize({width:390,height:844});
  await page.reload({waitUntil:'commit'});
  await page.getByLabel('Research action').selectOption('macro-release-example');
  await run.click();
  await page.getByLabel('Decision bar').selectOption({label:'2024-02-28'});
  await inspector.getByText(/Correct allocation.*2 attempts/).waitFor();
  assert.ok(await inspector.evaluate(el=>el.scrollWidth<=el.clientWidth && el.getBoundingClientRect().right<=innerWidth+1));
  await inspector.screenshot({path:path.join(output,'mobile.png')});
  await page.getByLabel('Target risky exposure (%)').fill('40');
  await page.getByRole('button',{name:'Check my allocation'}).click();
  await inspector.getByText(/Correct allocation.*hint used.*3 attempts/).waitFor();
  await page.setViewportSize({width:1440,height:960});
  await page.getByLabel('Research action').selectOption('history-scenario');
  await page.getByLabel('observations',{exact:true}).fill('340');
  await page.getByRole('button',{name:'Generate synthetic multi-asset history',exact:true}).click();
  const historyLink=page.locator('a[href*="/artifacts/quant_dataset/"][href$="/export"]');
  await historyLink.waitFor();
  const historyId=(await historyLink.getAttribute('href')).split('/').at(-2);
  await page.getByLabel('Research action').selectOption('hmm-multi-strategy');
  await page.getByLabel('Saved quant dataset',{exact:true}).selectOption(historyId);
  await page.getByLabel('initial train',{exact:true}).fill('200');
  await page.getByLabel('refit every',{exact:true}).fill('70');
  await page.getByLabel('iterations',{exact:true}).fill('80');
  await page.getByRole('button',{name:'Run HMM multi-strategy allocation',exact:true}).click();
  await page.getByRole('heading',{name:'Next-session downside forecast',exact:true}).waitFor();
  const forecastHref=await page.getByRole('link',{name:'Export complete evidence'}).getAttribute('href');
  const forecastRecord=await request('GET',new URL(forecastHref,page.url()).pathname.slice('/integrations/engine'.length));
  assert.equal(forecastRecord.status,200);
  const model=JSON.parse(forecastRecord.body);
  const forecast=model.results['Next-session downside forecast'];
  assert.equal(forecast.observations.length,140);
  assert.ok(forecast.observations.every(row=>row.origin_date<row.date && row.probability>=0 && row.probability<=1));
  const lesson=page.getByRole('region',{name:'HMM forecast exercise'});
  const checkedOrigins=[];
  const originSelect=lesson.getByLabel('Forecast origin');
  assert.equal(await originSelect.locator('option').count(),140);
  for(const [width,assisted] of [[1440,true],[390,false]]){
    await page.setViewportSize({width,height:960});
    if(!assisted) await lesson.getByRole('button',{name:'Try the next fitted model'}).click();
    const score=forecast.observations[Number(await originSelect.inputValue())];
    const state=model.results['HMM allocation'].regimes.find(r=>r.date===score.origin_date);
    const fit=model.fits.find(f=>f.fit===score.fit);
    const states=Object.entries(fit.state_labels);
    const trend=Number(states.find(([,label])=>label==='trend')[0]);
    const next=states.reduce((sum,[i,label])=>sum+state[label]*fit.transition[Number(i)][trend],0);
    assert.ok(Math.abs(next-state.next_trend)<1e-12);
    if(assisted){
      await lesson.getByLabel('Next trend probability').fill(next>.5?'0':'1');
      await lesson.getByRole('button',{name:'Check forecast'}).click();
      await lesson.getByRole('status').filter({hasText:/Recheck.*no in-panel guidance/}).waitFor();
      await lesson.getByText('Work through a two-state example',{exact:true}).click();
      await lesson.getByText(/0.43890625/).waitFor();
      await lesson.getByRole('button',{name:'Show transition hint'}).click();
    }
    await lesson.getByLabel('Next trend probability').fill(next.toFixed(4));
    await lesson.getByRole('button',{name:'Check forecast'}).click();
    await lesson.getByRole('status').filter({hasText:assisted?/Correct forecast.*guidance used.*2 recorded/:/Correct forecast.*no in-panel guidance.*1 recorded/}).waitFor();
    await lesson.getByText('Compare the two downside forecasts',{exact:true}).click();
    const scores=lesson.getByRole('table').last();
    for(const [label,loss] of [['HMM',score.hmm_brier],['Training frequency',score.baseline_brier]]){
      const displayed=Number((await scores.getByRole('row',{name:new RegExp(label)}).getByRole('cell').last().innerText()).replaceAll(',',''));
      assert.ok(Math.abs(displayed-loss)<=.00000001);
    }
    assert.ok(await lesson.evaluate(el=>el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().right<=innerWidth+1));
    await lesson.screenshot({path:path.join(output,`forecast-exercise-${width}.png`)});
    checkedOrigins.push({width,origin:score.origin_date,outcome:score.date,fit:score.fit,next_trend:next,assisted,
      hmm_brier:score.hmm_brier,baseline_brier:score.baseline_brier});
  }
  await originSelect.selectOption('0');
  await lesson.getByRole('status').filter({hasText:/Correct forecast.*guidance used.*2 recorded/}).waitFor();
  const allAttempts=await page.evaluate(()=>Object.keys(localStorage).filter(k=>k.startsWith('flagship.learning.hmm.v1.'))
    .map(k=>JSON.parse(localStorage.getItem(k))).filter(e=>e?.kind==='attempt'));
  assert.deepEqual(allAttempts.map(a=>a.hints).sort(),[0,0,2]);
  await writeFile(path.join(output,'forecast-exercise.json'),JSON.stringify({source:'Synthetic browser test',artifact:forecastHref,
    score_count:forecast.observations.length,checked_origins:checkedOrigins,attempts:allAttempts},null,2));
  await page.getByLabel('Research action').selectOption('survivorship-lab');
  await page.getByRole('button',{name:'Run survivorship bias laboratory',exact:true}).click();
  await page.getByRole('heading',{name:'Universe comparisons',exact:true}).waitFor();
  const exercise=page.getByRole('region',{name:'Delisting loss exercise'});
  await exercise.getByRole('button',{name:'Show hint',exact:true}).click();
  await exercise.getByLabel('Delisting loss (%)').fill('100');
  await exercise.getByRole('button',{name:'Check my calculation'}).click();
  await exercise.getByRole('status').filter({hasText:/Check the opening weights.*hint used/}).waitFor();
  if(process.env.FES_PROFITABILITY_EXPORT){
    const source=JSON.parse(await readFile(process.env.FES_PROFITABILITY_EXPORT,'utf8'));
    const seed="import json,sys; from evidence.storage import Store; r=json.load(open(sys.argv[1],encoding='utf-8')); print(Store(sys.argv[2]).put('quant_dataset',r['inputs']['history']))";
    const dataset=execFileSync(python,['-c',seed,process.env.FES_PROFITABILITY_EXPORT,path.join(environment.Q_FLAGSHIP_DATA,'evidence')],
      {cwd:engine,encoding:'utf8',windowsHide:true}).trim();
    assert.equal(dataset,source.configuration.history_id);
    await page.getByLabel('Research action').selectOption('published-profitability');
    const runFactor=page.getByRole('button',{name:'Test published annual profitability',exact:true});
    await page.getByLabel('Saved quant dataset',{exact:true}).selectOption(historyId);
    await runFactor.click();
    await page.getByText(/Select the frozen SEC filings/).first().waitFor();
    await page.getByLabel('Saved quant dataset',{exact:true}).selectOption(dataset);
    await runFactor.click();
    const filing=page.getByRole('region',{name:'Profitability filing inspector'});
    await filing.waitFor();
    const href=await page.getByRole('link',{name:'Export complete evidence'}).getAttribute('href');
    const response=await request('GET',new URL(href,page.url()).pathname.slice('/integrations/engine'.length));
    assert.equal(response.status,200);
    const measured=JSON.parse(response.body);
    assert.deepEqual(measured.results,source.results);
    const mobileChecks=[];
    for(const width of [1440,390]){
      await page.setViewportSize({width,height:900});
      await filing.getByLabel('Monthly formation').selectOption('0');
      await filing.getByLabel('Filing issuer').selectOption('MSFT');
      await filing.getByText(/rank 6 of 6/).waitFor();
      await filing.getByText(/14.70%/).waitFor();
      const accession='0001564590-20-034944';
      assert.ok((await filing.getByRole('link',{name:'SEC filing '+accession}).getAttribute('href')).endsWith(accession+'-index.htm'));
      await filing.screenshot({path:path.join(output,`profitability-${width}.png`)});
      await filing.getByLabel('Monthly formation').selectOption('59');
      const latest=source.results['Filing evidence'].issuer_ranks.find(r=>r.asset==='MSFT' && r.formation===source.results['Profitability test'].formations[59].formation);
      await filing.getByText(new RegExp('Filed '+latest.filed)).waitFor();
      assert.ok(await filing.evaluate(el=>el.scrollWidth<=el.clientWidth+1 && el.getBoundingClientRect().right<=innerWidth+1));
      mobileChecks.push({width,first_accession:accession,last_filing:latest.filed});
    }
    await writeFile(path.join(output,'profitability-browser.json'),JSON.stringify({same_saved_results:true,source_dataset:dataset,
      recovered_from_incompatible_data:true,metrics:measured.results['Profitability test'].metrics,checks:mobileChecks},null,2));
  }
  if(process.env.FES_DATED_PRICES){
    // Populate the isolated test registry using the same private source check as the CLI.
    const study=JSON.parse(execFileSync(python,[path.join(root,'research/validation/dated-allocation/run.py'),
      '--prices',process.env.FES_DATED_PRICES],{cwd:engine,env:environment,encoding:'utf8',windowsHide:true}));
    await page.getByLabel('Research action').selectOption('dated-allocation');
    const runStudy=page.getByRole('button',{name:'Compare dated Dow energy policies',exact:true});
    await page.getByText('Record a research plan',{exact:true}).click();
    await page.getByLabel('Trial family',{exact:true}).fill('Dated energy browser verification');
    await page.getByLabel('Comparison baseline',{exact:true}).fill('Static same-calendar sleeve');
    await page.getByLabel('Saved quant dataset',{exact:true}).selectOption(historyId);
    await runStudy.click();
    await page.getByText(/Select the Dow energy archive imported/).first().waitFor();
    await page.getByLabel('Saved quant dataset',{exact:true}).selectOption(study.history_id);
    await runStudy.click();
    await page.getByRole('heading',{name:'Policy comparisons',exact:true}).waitFor();
    const href=await page.getByRole('link',{name:'Export complete evidence'}).getAttribute('href');
    const evidence=await request('GET',new URL(href,page.url()).pathname.slice('/integrations/engine'.length));
    const result=JSON.parse(evidence.body);
    assert.deepEqual(result.results['Policy comparisons'].trials,study.trials);
    const file=path.join(output,'dated-allocation.json');
    await writeFile(file,evidence.body);
    assert.equal(JSON.parse(execFileSync(python,['-m','qresearch.replay',file],{cwd:engine,encoding:'utf8'})).exact,true);
    for(const width of [1440,390]){
      await page.setViewportSize({width,height:900});
      await page.getByLabel('Inspect result table').selectOption({label:'Decision coverage / membership'});
      await page.getByLabel('Inspect result table').scrollIntoViewIfNeeded();
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      await page.screenshot({path:path.join(output,'dated-allocation-'+width+'.png')});
    }
    await page.getByRole('tab',{name:'Artifact library'}).click();
    const index=page.getByRole('region',{name:'Experiment index'});
    await index.getByLabel('Search experiments').fill('Dated energy browser verification');
    await index.getByRole('button',{name:'Search',exact:true}).click();
    await index.getByLabel('Run status').selectOption('failed');
    await index.getByText(/Select the Dow energy archive imported/).waitFor();
    await index.getByRole('button',{name:'Inspect attempt'}).click();
    await index.getByLabel('Run status').selectOption('completed');
    await index.getByLabel('Paired finding').selectOption('inconclusive');
    await index.getByText(/95% interval includes zero/).waitFor();
    await index.getByText('Experiment record',{exact:true}).click();
    await index.getByText('Static same-calendar sleeve',{exact:true}).waitFor();
    const rendering=[];
    for(const width of [1440,390]){
      await page.setViewportSize({width,height:900});
      const seconds=[];
      for(let repeat=0;repeat<4;repeat++){
        await index.getByLabel('Paired finding').selectOption('');
        await index.getByLabel('Search experiments').fill('survivorship-lab');
        await index.getByRole('button',{name:'Search',exact:true}).click();
        await index.getByRole('button',{name:'Inspect saved result'}).click();
        await page.getByRole('heading',{name:'Universe comparisons',exact:true}).waitFor();
        await index.getByLabel('Search experiments').fill('Dated energy browser verification');
        await index.getByRole('button',{name:'Search',exact:true}).click();
        await index.getByLabel('Paired finding').selectOption('inconclusive');
        await index.getByText(/95% interval includes zero/).waitFor();
        const start=performance.now();
        await index.getByRole('button',{name:'Inspect saved result'}).click();
        await page.getByRole('heading',{name:'Policy comparisons',exact:true}).waitFor();
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        if(repeat)seconds.push((performance.now()-start)/1000);
      }
      rendering.push({width,height:900,seconds,median_seconds:[...seconds].sort((a,b)=>a-b)[1]});
    }
    await writeFile(path.join(output,'result-opening-times.json'),JSON.stringify({browser:browser.version(),
      method:'First opening at each viewport excluded. Three timed clicks through the isolated ASGI transport, result rendering and two animation frames. Includes Playwright interaction time, excludes provider acquisition.',rendering},null,2));
    await index.getByRole('button',{name:'Inspect saved result'}).click();
    await page.getByRole('heading',{name:'Policy comparisons',exact:true}).waitFor();
    assert.equal(await page.getByRole('link',{name:'Export complete evidence'}).getAttribute('href'),href);
    await index.getByLabel('Paired finding').selectOption('');
    await index.getByLabel('Search experiments').fill('survivorship-lab');
    await index.getByRole('button',{name:'Search',exact:true}).click();
    await index.getByRole('button',{name:'Inspect saved result'}).click();
    await page.getByRole('heading',{name:'Universe comparisons',exact:true}).waitFor();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  }
  if(process.env.FES_NIFTY_MEMBERSHIP_ARCHIVE){
    const check=JSON.parse(execFileSync(python,[path.join(root,'research/validation/nifty-membership/run.py'),
      '--archive',process.env.FES_NIFTY_MEMBERSHIP_ARCHIVE,'--store',path.join(environment.Q_FLAGSHIP_DATA,'evidence'),
      '--output',path.join(output,'nifty-membership')],{cwd:engine,env:environment,encoding:'utf8',windowsHide:true}));
    assert.deepEqual(check.roster_checks.map(row=>row.matching_isins),[50,50,50,50]);
    await page.getByRole('tab',{name:'Artifact library'}).click();
    const index=page.getByRole('region',{name:'Experiment index'});
    for(const width of [1440,390]){
      await page.setViewportSize({width,height:900});
      await index.getByLabel('Search experiments').fill('March 2021 reconstitution');
      await index.getByRole('button',{name:'Search',exact:true}).click();
      await index.getByText(/Insufficient historical coverage/).waitFor();
      await index.getByRole('button',{name:'Inspect saved result'}).click();
      await page.getByRole('heading',{name:'Formation coverage',exact:true}).waitFor();
      const inspector=page.getByRole('region',{name:'Historical membership inspector'});
      await inspector.getByLabel('Formation time').selectOption('2021-03-31T03:44:59+00:00');
      await inspector.getByLabel('Security at formation').selectOption(check.added_isin);
      await inspector.getByText('unknown',{exact:true}).first().waitFor();
      await inspector.getByLabel('Formation time').selectOption('2021-03-31T03:45:00+00:00');
      await inspector.getByText('member',{exact:true}).waitFor();
      await inspector.getByLabel('Security at formation').selectOption(check.removed_isin);
      await inspector.getByText('removed',{exact:true}).waitFor();
      const source=inspector.locator('details');
      if(!await source.evaluate(el=>el.open))await source.getByText('Source for this state').click();
      await source.getByText(/ind_prs23022021/).waitFor();
      await page.getByLabel('Inspect result table').selectOption({label:'Security history / observations'});
      const href=await page.getByRole('link',{name:'Export complete evidence'}).getAttribute('href');
      assert.ok(href.includes(check.result_id));
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      await inspector.screenshot({path:path.join(output,`nifty-membership-${width}.png`)});
    }
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({output,replay,coverage:artifact.results['Sample coverage'].metrics,forecast:forecast.metrics,errors}));
} catch(error) {
  console.error({errors,trace:trace.slice(-15),body:(await page?.locator('body').innerText({timeout:1500}).catch(()=>''))?.slice(0,1200)});
  throw error;
} finally {
  await browser?.close();
  server.stdin.end();
}
