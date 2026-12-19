// Exercise the real desktop-service process and isolated profile in Edge. This is not a WebView2 test.
import assert from 'node:assert/strict';
import {execFileSync,spawn} from 'node:child_process';
import {createHash,randomBytes} from 'node:crypto';
import {once} from 'node:events';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';

const {chromium}=createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE||'playwright');
const service=fileURLToPath(new URL('./desktop-service.mjs',import.meta.url));
const build=(await readFile(new URL('../dist/server/BUILD_ID',import.meta.url),'utf8')).trim();
const nonce=randomBytes(16).toString('hex');
const t0=performance.now();
const child=spawn(process.execPath,[service],{windowsHide:true,stdio:['pipe','pipe','inherit']});
const exited=once(child,'exit');
const output=createInterface({input:child.stdout});
const timings={};
const errors=[], refused=new Set();
let browser,folder,origin;
const elapsed=()=>Math.round(performance.now()-t0);
try{
  child.stdin.write(JSON.stringify({protocol:1,build,nonce})+'\n');
  const [line]=await Promise.race([once(output,'line'),exited.then(()=>{throw Error('No owner receipt');})]);
  const {nonce:echo,...info}=JSON.parse(line);
  assert.equal(echo,nonce);
  assert.equal(info.build,build);
  assert.equal(info.pid,child.pid);
  assert.equal(info.mode,'synthetic');
  assert.equal(info.execution,'disabled');
  assert.match(info.profile,/^monument-preview-[a-zA-Z0-9]{6}$/);
  origin='http://127.0.0.1:'+info.port;
  folder=fileURLToPath(new URL('../../../outputs/verification/'+info.profile+'/browser',import.meta.url));
  await mkdir(folder);
  console.log(folder);
  timings.ready=elapsed();
  browser=await chromium.launch(process.env.Q_E2E_BROWSER_EXECUTABLE
    ?{executablePath:process.env.Q_E2E_BROWSER_EXECUTABLE}
    :{channel:process.env.Q_E2E_BROWSER_CHANNEL||'msedge'});
  const context=await browser.newContext({viewport:{width:1440,height:900}});
  await context.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
  context.on('page',tab=>tab.on('pageerror',e=>errors.push(e.name)));
  context.on('response',r=>{
    if (r.status()>=400)refused.add(r.status()+' '+new URL(r.url()).pathname);
  });
  const page=await context.newPage();
  timings.browser=elapsed();
  if(process.argv.includes('--fes-first')){
    await page.goto(origin+'/');
    await page.locator('.plot-panel path.recharts-line-curve').first().waitFor();
    await page.waitForFunction(()=>document.querySelectorAll('.plot-panel path.recharts-line-curve').length===3);
    timings.firstFes=elapsed();
    assert.equal(page.url(),origin+'/');
    await page.screenshot({path:join(folder,'direct-fes.png')});
    await page.locator('.fes-monument-link').click();
  }else await page.goto(origin+'/monument');
  const ready=tab=>tab.locator('.mn-status[data-good=true] strong').filter({hasText:'Analysis ready'}).waitFor();
  await ready(page);
  timings.monument=elapsed();
  const id=new URL(page.url()).searchParams.get('snapshot');
  assert.match(id,/^[0-9a-f]{64}$/);
  const check=await page.evaluate(()=>[
    getComputedStyle(document.querySelector('.mn')).backgroundColor,
    getComputedStyle(document.querySelector('.mn-logo')).backgroundImage.includes('/monument.png'),
    document.querySelector('.mn-status').innerText.includes('42/42 usable'),
  ]);
  assert.deepEqual(check,['rgb(0, 0, 0)',true,true]);
  const mark=await (await fetch(origin+'/monument.png')).arrayBuffer();
  const logo=createHash('sha256').update(new Uint8Array(mark)).digest('hex');
  assert.equal(logo,'b20e76d3d56ec1b914850fcd9088b51f00a09e2f5f32f771fdf6318e44d8799a');
  await page.screenshot({path:join(folder,'monument.png')});
  await page.getByRole('button',{name:'Correlation lab',exact:true}).click();
  const lab=page.getByRole('dialog',{name:'Correlation lab',exact:true});
  await lab.getByText('0.4071',{exact:true}).waitFor();
  const study=new URL(page.url()).searchParams.get('correlation');
  assert.match(study,/^[a-f0-9]{64}$/);
  const saving=page.waitForEvent('download');
  await lab.getByRole('link',{name:'Export study',exact:true}).click();
  const download=await saving;
  assert.equal(download.suggestedFilename(),'monument-correlation-'+study+'.json');
  const file=join(folder,download.suggestedFilename());
  await download.saveAs(file);
  const saved=JSON.parse(await readFile(file,'utf8'));
  assert.equal(saved.id,study);
  assert.equal(saved.body.snapshot.id,id);
  assert.equal(saved.body.study.execution,'disabled');
  await page.keyboard.press('Escape');
  await lab.waitFor({state:'hidden'});
  timings.correlation=elapsed();
  const variance=await verifyVariance(page,folder,id);
  timings.variance=elapsed();
  await page.getByRole('button',{name:'Direction study',exact:true}).click();
  const direction=page.getByRole('dialog',{name:'Direction study',exact:true});
  await direction.getByLabel('Direction sample').getByText('80 / 80').waitFor();
  const directionId=new URL(page.url()).searchParams.get('direction');
  assert.match(directionId,/^[a-f0-9]{64}$/);
  const event=page.waitForEvent('download');
  await direction.getByRole('link',{name:'Export direction',exact:true}).click();
  const research=await event;
  assert.equal(research.suggestedFilename(),'monument-direction-'+directionId+'.json');
  const dest=join(folder,research.suggestedFilename());
  await research.saveAs(dest);
  const result=JSON.parse(await readFile(dest,'utf8'));
  assert.equal(result.id,directionId);
  assert.equal(result.body.study.matches.length,160);
  assert.equal(result.body.study.execution,'disabled');
  assert.equal(result.body.study.signal,'NO SIGNAL');
  await page.keyboard.press('Escape');
  await direction.waitFor({state:'hidden'});
  assert.equal(new URL(page.url()).searchParams.get('snapshot'),id);
  timings.direction=elapsed();
  await page.getByRole('button',{name:'Replay charts',exact:true}).click();
  await page.getByRole('button',{name:'Momentum & activity',exact:true}).click();
  const momentum=page.getByRole('dialog',{name:'Momentum & activity',exact:true});
  await momentum.getByRole('table',{name:'Volume comparison'}).waitFor();
  const key=new URL(page.url()).searchParams.get('momentum');
  assert.match(key,/^[a-f0-9]{64}$/);
  const capture=page.waitForEvent('download');
  await momentum.getByRole('link',{name:'Export momentum',exact:true}).click();
  const activity=await capture;
  assert.equal(activity.suggestedFilename(),'monument-momentum-'+key+'.json');
  const activityPath=join(folder,activity.suggestedFilename());
  await activity.saveAs(activityPath);
  const sample=JSON.parse(await readFile(activityPath,'utf8'));
  assert.equal(sample.id,key);
  assert.equal(sample.body.study.request.tape,new URL(page.url()).searchParams.get('tape'));
  assert.equal(sample.body.study.history.length,30);
  assert.equal(sample.body.study.signal,'NO SIGNAL');
  assert.equal(sample.body.study.execution,'disabled');
  await page.keyboard.press('Escape');
  await momentum.waitFor({state:'hidden'});
  await page.keyboard.press('Escape');
  await page.getByRole('dialog',{name:'Linked charts'}).waitFor({state:'hidden'});
  timings.momentum=elapsed();
  const opened=context.waitForEvent('page');
  await page.getByRole('link',{name:'FES Research'}).click();
  const fes=await opened;
  await fes.locator('.fes-monument-link').waitFor();
  await fes.waitForFunction(()=>{
    const lab=document.querySelector('.learning-lab'), metrics=lab?.querySelector('.learn-metrics');
    return lab && metrics && getComputedStyle(metrics).display==='grid' &&
      getComputedStyle(lab).getPropertyValue('--learn-text').trim() && lab.scrollWidth<=lab.clientWidth+1 &&
      lab.querySelectorAll('.plot-panel path.recharts-line-curve').length===3;
  },undefined,{timeout:9000});
  await fes.evaluate(()=>document.fonts.ready.then(()=>true));
  timings.fes=elapsed();
  assert.equal(new URL(fes.url()).origin,origin);
  await fes.screenshot({path:join(folder,'fes.png')});
  await fes.locator('.fes-monument-link').click();
  await ready(fes);
  assert.equal(new URL(fes.url()).searchParams.get('snapshot'),id);
  await fes.close();
  const socket=page.waitForEvent('websocket',{predicate:s=>s.url().endsWith('/monitor/stream')});
  await page.getByRole('button',{name:'Capture log'}).click();
  const ws=await socket;
  const disconnected=ws.waitForEvent('close',{timeout:15000});
  await page.getByText('Capture stream connected',{exact:true}).waitFor();
  timings.connected=elapsed();
  assert.equal((await fetch(origin+'/integrations/engine/api/paper/deployments')).status,403);
  assert.equal((await fetch(origin+'/integrations/internal/paper-feed')).status,403);
  const beforeClose=elapsed();
  child.stdin.end();
  await disconnected;
  assert.equal((await exited)[0],0);
  timings.shutdown=elapsed()-beforeClose;
  const close=JSON.parse(await readFile(join(folder,'..','desktop-closed.json'),'utf8'));
  assert.equal(close.pid,info.pid);
  assert.equal(close.outcome,'owner-stopped');
  assert.deepEqual(errors,[]);
  for(const port of [info.port,info.callback,info.enginePort])
    await assert.rejects(fetch('http://127.0.0.1:'+port+'/',{signal:AbortSignal.timeout(3000)}),
      e=>['ECONNREFUSED','UND_ERR_SOCKET','ECONNRESET'].includes(e.cause?.code));
  const proof={...info,browser:browser.version(),timings,close,errors,refused:[...refused],id,logo,variance,streamClosed:true,portsClosed:true};
  await writeFile(join(folder,'verification.json'),JSON.stringify(proof),{flag:'wx'});
  console.log(JSON.stringify(proof));
} catch(error){
  if(folder)await browser?.contexts()[0]?.pages()[0]?.screenshot({path:join(folder,'failure.png')}).catch(()=>{});
  throw error;
}finally{
  child.stdin.end();
  output.close();
  await browser?.close();
  await exited;
}

async function verifyVariance(page,folder,snapshot){
  const panel=page.getByRole('dialog',{name:'Variance study',exact:true});
  const table=panel.getByRole('table',{name:'Forecast comparison',exact:true});
  const setting=name=>panel.getByLabel(name,{exact:true});
  const cases=[['rolling','complete',[80,77]],['rolling','late',[70,64]],
    ['expanding','late',[70,64]],['expanding','complete',[80,73]]];
  const ids=new Set(), proof=[], files=[];
  const current=()=>new URL(page.url()).searchParams.get('variance');
  const engineDir=fileURLToPath(new URL('../../engine/',import.meta.url));
  const auditDir=fileURLToPath(new URL('../../../research/validation/',import.meta.url));
  const python=process.env.Q_ENGINE_PYTHON||join(engineDir,'.venv',
    process.platform==='win32'?'Scripts/python.exe':'bin/python');
  // Match serve.py before importing NumPy. BLAS reduction order affects the saved GARCH fit.
  const env={...process.env};
  for(const key of ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'])
    env[key]??='1';
  const run=(args,cwd)=>JSON.parse(execFileSync(python,['-B',...args],
    {cwd,env,encoding:'utf8',timeout:60_000,windowsHide:true}));
  await page.getByRole('button',{name:'Variance study',exact:true}).click();
  await panel.getByText('Synthetic walk-forward · Independent of chain · No signal · Execution disabled',{exact:true}).waitFor();
  for(const [window,scenario,common] of cases){
    const prior=proof.at(-1)?.id??null;
    if(prior){
      if(await setting('Variance training').inputValue()!==window)
        await setting('Variance training').selectOption(window);
      else await setting('Variance coverage').selectOption(scenario);
    }
    await page.waitForFunction(previous=>{
      const key=new URL(location.href).searchParams.get('variance');
      return /^[0-9a-f]{64}$/.test(key||'') && key!==previous;
    },prior,{timeout:45_000});
    await table.waitFor();
    const key=current();
    assert.ok(!ids.has(key),'Distinct presets must not share a study ID');
    ids.add(key);
    assert.equal(await setting('Variance training').inputValue(),window);
    assert.equal(await setting('Variance coverage').inputValue(),scenario);
    assert.equal(await table.locator('tbody tr').count(),13);
    for(const [i,split] of ['Validation','Reserved test'].entries()){
      await panel.getByRole('button',{name:split,exact:true}).click();
      await setting('Evaluation sample').getByText(common[i]+' / 80',{exact:true}).waitFor();
    }
    const saving=page.waitForEvent('download');
    await panel.getByRole('link',{name:'Export forecasts',exact:true}).click();
    const download=await saving;
    const filename='monument-variance-'+key+'.json';
    assert.equal(download.suggestedFilename(),filename);
    const file=join(folder,filename);
    await download.saveAs(file);
    files.push(file);
    const raw=await readFile(file);
    const saved=JSON.parse(raw);
    assert.equal(saved.id,key);
    assert.deepEqual(saved.body.study.request,{window,scenario});
    const verified=run(['-m','monument.variance',file],engineDir);
    assert.deepEqual(verified,{id:key,verified:true,execution:'disabled',signal:'NO SIGNAL',
      protocol:saved.body.study.protocol,scenario,window,common,issues:160});
    proof.push({...verified,filename,sha256:createHash('sha256').update(raw).digest('hex')});
  }
  const audits=run(['-c',[
    'import json, sys','from pathlib import Path','from audit_monument_variance import audit',
    'print(json.dumps([audit(json.loads(Path(p).read_bytes())) for p in sys.argv[1:]]))',
  ].join('\n'),...files],auditDir);
  assert.equal(audits.length,cases.length);
  for(const [i,row] of proof.entries()){
    assert.equal(audits[i].id,row.id);
    assert.deepEqual(audits[i].common,row.common);
    assert.ok(audits[i].comparisons>0);
    row.audit=audits[i];
  }
  const last=current();
  await page.reload();
  await table.waitFor({timeout:45_000});
  assert.equal(current(),last);
  assert.equal(await setting('Variance training').inputValue(),'expanding');
  assert.equal(await setting('Variance coverage').inputValue(),'complete');
  await page.screenshot({path:join(folder,'variance.png')});
  await page.keyboard.press('Escape');
  await panel.waitFor({state:'hidden'});
  assert.equal(current(),null);
  assert.equal(new URL(page.url()).searchParams.get('snapshot'),snapshot);
  return proof;
}
