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
const output=await mkdtemp(path.join(base,'performance-'));
const screenshots=path.join(output,'screenshots');
await mkdir(screenshots,{recursive:true});
for(const key of Object.keys(process.env)){
  if(/GROWW|ANGEL|SMARTAPI|IBKR|ALPACA|MASSIVE|TOKEN|API_KEY|API_SECRET|PASSWORD/i.test(key))delete process.env[key];
}
Object.assign(process.env,{Q_ENGINE_PYTHON:path.join(root,'apps/engine/.venv/Scripts/python.exe'),
  Q_PERSONAL_DATA:path.join(output,'personal'),Q_FLAGSHIP_DATA:path.join(output,'engine'),Q_PAPER_DATA:path.join(output,'paper'),
  CLOUDFLARE_CF_FETCH_ENABLED:'false',WRANGLER_SEND_METRICS:'false'});
const probe=createServer().listen(0,'127.0.0.1');await once(probe,'listening');
const port=probe.address().port;await new Promise(resolve=>probe.close(resolve));
process.env.Q21_WEB_PORT=String(port);
const {createGateway}=await import('../../gateway/server.mjs');
const {MarketDataService}=await import('../../gateway/market-data.mjs');
const {EngineBridge}=await import('../../gateway/engine.mjs');
const engine=new EngineBridge(), market=new MarketDataService({root:path.join(output,'market'),request:async()=>{throw Error('Market requests disabled during performance acceptance');}});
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
  browser=await chromium.launch({channel:process.env.Q_E2E_BROWSER_CHANNEL||'msedge',headless:true});
  page=await browser.newPage({viewport:{width:1440,height:1024}});
  page.setDefaultTimeout(45000);
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  const button=name=>page.getByRole('button',{name,exact:true});
  const shot=name=>page.screenshot({path:path.join(screenshots,name+'.png'),animations:'disabled'});
  await page.goto(origin,{waitUntil:'commit'});await page.getByText('Reference experiment',{exact:true}).waitFor();
  await button('Research evidence').first().click();
  const view=page.getByRole('region',{name:'Research performance experiments'});
  await view.waitFor();
  await view.locator('summary').click();
  assert.equal(await view.locator('details tbody tr').count(),10);
  assert.match(await view.innerText(),/static led 0.63 to 0.57/);
  await shot('evidence');
  const download=page.waitForEvent('download');
  await view.getByRole('button',{name:'Download experiment summary and hashes'}).click();
  const file=await (await download).path();
  assert.deepEqual(JSON.parse(await readFile(file,'utf8')),JSON.parse(await readFile(path.join(root,'research/performance/dashboard.json'),'utf8')));
  assert.deepEqual(errors,[]);
  console.log('Evidence view and export verified',output);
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
