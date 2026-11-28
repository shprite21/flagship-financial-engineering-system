// Real browser → Vite proxy → loopback gateway → Python → SQLite acceptance.
// Run from apps/web with an installed Playwright module and browser channel.
import assert from 'node:assert/strict';
import {spawn,execFileSync} from 'node:child_process';
import {once} from 'node:events';
import {mkdir, mkdtemp, writeFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {createServer} from 'node:net';
import path from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {fileURLToPath} from 'node:url';

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const root = path.resolve(web, '../..');
const require = createRequire(import.meta.url);
const {chromium} = require(process.env.Q_PLAYWRIGHT_MODULE || 'playwright');
const directory = path.join(root, 'outputs', 'verification');
await mkdir(directory, {recursive:true});
const output = await mkdtemp(path.join(directory, 'synthetic-personal-'));
for (const name of Object.keys(process.env)) {
  if (/GROWW|ANGEL|SMARTAPI|IBKR|ALPACA|MASSIVE|TOKEN|API_KEY|API_SECRET|PASSWORD/i.test(name)) delete process.env[name];
}
Object.assign(process.env, {
  Q_PERSONAL_DATA:path.join(output, 'personal'), Q_FLAGSHIP_DATA:path.join(output, 'flagship'),
  Q_PAPER_DATA:path.join(output, 'paper'), Q_ENGINE_PYTHON:path.join(root, 'apps/engine/.venv/Scripts/python.exe'),
  WRANGLER_SEND_METRICS:'false', CLOUDFLARE_CF_FETCH_ENABLED:'false',
});
const probe = createServer();
probe.listen(0, '127.0.0.1');
await once(probe, 'listening');
const webPort = probe.address().port;
await new Promise(resolve => probe.close(resolve));
process.env.Q21_WEB_PORT = String(webPort);
const {createGateway} = await import('../../gateway/server.mjs');
const {MarketDataService} = await import('../../gateway/market-data.mjs');
const {EngineBridge} = await import('../../gateway/engine.mjs');
const engine = new EngineBridge();
const market = new MarketDataService({root:path.join(output, 'market'), request:async () => {
  throw new Error('External market requests are disabled in this synthetic acceptance');
}});
const gateway = createGateway({engine, market, codex:{stop(){}}});
gateway.listen(0, '127.0.0.1');
await once(gateway, 'listening');
process.env.Q21_GATEWAY_PORT = String(gateway.address().port);

// The instrument prices and calendar below are entirely synthetic. The day-one
// fee, two cash contributions, units, closing cash and NAV are independent controls.
const columns = ['kind','date','instrument','wrapper','quantity','price','amount','fees','fill_id','reference','folio','convention','published'];
function csv(rows) {
  return [columns.join(','), ...rows.map(row => columns.map(k => row[k] ?? '').join(','))].join('\n');
}
function fixtures() {
  const dates = [];
  for (const cursor = new Date('2025-01-06T00:00:00Z'); dates.length < 185; cursor.setUTCDate(cursor.getUTCDate()+1)) {
    if (![0,6].includes(cursor.getUTCDay())) dates.push(cursor.toISOString().slice(0,10));
  }
  const [first, second] = dates;
  const last = dates.at(-1);
  const account = [
    {kind:'deposit', date:first, amount:10000, reference:'SYN-DEPOSIT-1'},
    {kind:'buy', date:first, instrument:'SYN-STOCK', wrapper:'stock', quantity:40, price:100, fees:10, fill_id:'SYN-FILL-1'},
    {kind:'deposit', date:second, amount:5000, reference:'SYN-DEPOSIT-2'},
    {kind:'buy', date:second, instrument:'SYN-ETF', wrapper:'etf', quantity:10, price:20, fill_id:'SYN-FILL-2'},
    {kind:'buy', date:second, instrument:'SYN-FUND-DIRECT-GROWTH', wrapper:'fund', folio:'SYN-FOLIO', quantity:2.5, price:80, fill_id:'SYN-ALLOTMENT-3'},
    {kind:'sell', date:dates[80], instrument:'SYN-ETF', wrapper:'etf', quantity:2, price:20, fill_id:'SYN-FILL-4'},
  ];
  const levels = [];
  dates.forEach((d, t) => {
    levels.push({kind:'session',date:d});
    [['SYN-STOCK',100,'raw'], ['SYN-ETF',20,'raw'], ['SYN-FUND-DIRECT-GROWTH',80,'nav']].forEach(([instrument, base, convention], i) => {
      const price = t <= 1 || t === dates.length-1 || t === 80 ? base : (base*(1+.02*Math.sin(t*(i+1)/8)+.014*Math.cos(t/(i+3)))).toFixed(4);
      levels.push({kind:'mark',date:d,instrument,price,convention,published:d+'T15:30:00+05:30'}, {kind:'return_level',date:d,instrument,price,published:d+'T15:30:00+05:30'});
    });
    levels.push({kind:'benchmark',date:d,instrument:'NIFTY 50 TRI',price:100,convention:'TRI'});
  });
  // Bank/broker transaction files, observations and an independent appraisal arrive separately.
  const closing = [
    {kind:'cash_snapshot',date:last,amount:10630},
    {kind:'value_snapshot',date:last,amount:14990},
    {kind:'unsettled_snapshot',date:last,amount:0},
    {kind:'holding',date:last,instrument:'SYN-STOCK',quantity:40,amount:4000},
    {kind:'holding',date:last,instrument:'SYN-ETF',quantity:8,amount:160},
    {kind:'holding',date:last,instrument:'SYN-FUND-DIRECT-GROWTH',folio:'SYN-FOLIO',quantity:2.5,amount:200},
  ];
  return {first, second, last, account, levels, closing, discrepancy:[{kind:'cash_snapshot',date:last,amount:10629}]};
}

const origin = `http://127.0.0.1:${webPort}`;
const api = '/integrations/engine/api/portfolio/personal';
const fixture = fixtures();
let browser, site, page;
let webDiagnostics = '';
async function stopEngine() {
  if (!engine.child) return;
  const child = engine.child;
  const exited = once(child, 'exit');
  engine.stop();
  await exited;
}
async function waitSite() {
  for (let i = 0; i < 120; i++) {
    if (site.exitCode !== null) throw new Error('Terminal exited before serving a page. '+webDiagnostics);
    try {
      const response = await fetch(origin, {signal:AbortSignal.timeout(1500)});
      if (response.ok) return;
    } catch { /* Vite compiles the first request. */ }
    await delay(500);
  }
  throw new Error('Timed out waiting for terminal. '+webDiagnostics);
}

function button(name) { return page.getByRole('button', {name, exact:true}); }
function observedPost(match) {
  return page.waitForResponse(response =>
    response.request().method() === 'POST' && new URL(response.url()).pathname.startsWith(api) &&
    match.test(new URL(response.url()).pathname.slice(api.length)));
}
async function postAction(name, match) {
  const [response] = await Promise.all([observedPost(match), button(name).click()]);
  assert.ok(response.ok(), 'Unexpected '+name+' HTTP '+response.status()+' '+await response.text());
  return response.json();
}
async function upload(name, rows) {
  const input = page.getByLabel('Statement file', {exact:true});
  await input.setInputFiles({name:'SYNTHETIC-'+name+'.csv', mimeType:'text/csv', buffer:Buffer.from(csv(rows))});
  await postAction('Preview rows', /preview/);
  const receipt = await postAction('Confirm batch', /confirm/);
  assert.equal(receipt.counts.accepted, rows.length, name+' accepted count');
  assert.equal(receipt.counts.deferred+receipt.counts.rejected, 0);
  return receipt;
}
async function openPortfolio() {
  await page.goto(origin, {waitUntil:'commit',timeout:120000});
  await page.waitForFunction(()=>localStorage.getItem('q21-workspace-real-v2')!==null);
  await button('Personal portfolio').click();
  await button('Transactions and Reconciliation').waitFor();
}
async function verify() {
  site = spawn(process.execPath, [path.join(web,'node_modules/vinext/dist/cli.js'),'dev','--port',String(webPort)], {
    cwd:web, env:process.env, windowsHide:true, stdio:['ignore','pipe','pipe'],
  });
  for (const stream of [site.stdout,site.stderr]) stream.on('data',chunk => { webDiagnostics = (webDiagnostics+chunk).slice(-5000); });
  await waitSite();
  browser = await chromium.launch({channel:process.env.Q_E2E_BROWSER_CHANNEL || 'msedge', headless:true});
  page = await browser.newPage({viewport:{width:1500,height:1000}});
  page.setDefaultTimeout(120000);
  const errors = [];
  page.on('pageerror', e => {errors.push(e.message);console.error('Browser error',e.message);});
  page.on('requestfailed',r=>{if(r.resourceType()==='script')console.error('Module unavailable',new URL(r.url()).pathname,r.failure()?.errorText);});
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    return url.protocol === 'data:' || url.origin === origin ? route.continue() : route.abort();
  });
  await openPortfolio();
  await button('Transactions and Reconciliation').click();
  await upload('transactions',fixture.account);
  await upload('levels',fixture.levels);
  await upload('closing',fixture.closing);
  await button('Overview').last().click();
  await page.getByText(/14,990/).first().waitFor();
  const before=await page.evaluate(async url=>(await fetch(url+'/view',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})).json(),api);
  assert.equal(before.overview.nav,14990);
  assert.equal(before.overview.cash,10630);
  assert.equal(before.checks.length,9);
  assert.ok(before.checks.every(x=>x.status==='matched'));
  assert.equal(before.performance.series.at(-1).benchmark_wealth,15000);
  await page.screenshot({path:path.join(output,'synthetic-overview.png')});
  await button('Holdings and Allocation').click();
  await page.getByLabel('Find instrument').fill('SYN-ETF');
  const position=page.getByRole('row').filter({hasText:'SYN-ETF'});
  assert.equal(await position.count(),1);
  assert.equal(await position.getByRole('cell').nth(1).innerText(),'8');
  await button('Performance').click();
  await page.getByRole('heading',{name:'Wealth with matched cash flows · INR'}).waitFor();
  await button('Risk').last().click();
  await page.getByRole('heading',{name:'Historical account returns and losses'}).waitFor();
  const components=Object.values(before.risk.sample.contributions).map(r=>r.component);
  assert.ok(Math.abs(components.reduce((a,b)=>a+b,0)-before.risk.sample.volatility)<1e-10);

  await page.getByRole('navigation',{name:'Personal portfolio sections'}).getByRole('button',{name:'Research',exact:true}).click();
  const checkWorkbench = async (module, instruments, heading) => {
    await page.getByLabel('Workbench',{exact:true}).selectOption(module);
    for (const name of instruments) await page.getByLabel(name,{exact:true}).check();
    await button('Open in workbench').click();
    await page.getByText(/Private portfolio study/).waitFor();
    await page.getByRole('heading',{name:heading,exact:true}).first().waitFor();
    await page.getByRole('link',{name:'Return to portfolio snapshot'}).click();
    await page.getByRole('navigation',{name:'Personal portfolio sections'}).getByRole('button',{name:'Research',exact:true}).click();
  };
  await checkWorkbench('risk',[],'Multi-asset risk simulation');
  await checkWorkbench('regime',['SYN-STOCK','SYN-ETF'],'Regime-switching trading');
  await checkWorkbench('pairs',['SYN-STOCK','SYN-ETF'],'Cointegration statistical arbitrage');
  await checkWorkbench('pricing',['SYN-STOCK'],'Derivatives pricing and market making');
  await Promise.all([page.waitForResponse(r=>r.url().endsWith('/view')&&r.request().method()==='POST'),page.getByLabel('As of',{exact:true}).fill(fixture.account[1].date)]);
  await page.getByText('Reconstructed through '+fixture.account[1].date,{exact:true}).waitFor();
  await page.getByLabel('Workbench',{exact:true}).selectOption('risk');
  await button('Open in workbench').click();
  await page.getByRole('alert').filter({hasText:/same-date mark|consecutive common|fully valued/}).waitFor();
  const previousPid = engine.runtimePid;
  await stopEngine();
  await page.goto(origin+'/?page=Personal%20portfolio',{waitUntil:'commit'});
  await button('Transactions and Reconciliation').waitFor();
  await button('Transactions and Reconciliation').click();
  await upload('conflicting-cash',fixture.discrepancy);
  assert.ok(previousPid && engine.runtimePid && engine.runtimePid !== previousPid, 'Engine must restart');
  await page.getByRole('navigation',{name:'Personal portfolio sections'}).getByRole('button',{name:'Research',exact:true}).click();
  const saved=await postAction('Save research report', /reports$/);
  const report=await (await page.request.get(origin+api+'/reports/'+saved.id+'/json')).json();
  const markdown=await (await page.request.get(origin+api+'/reports/'+saved.id+'/markdown')).text();
  assert.ok(markdown.includes('Statement reconciliation')&&markdown.includes('Paired next-session forecast losses'));
  assert.equal(report.overview.nav,14990);
  assert.equal(report.checks.filter(x=>x.status==='difference')[0].difference,1);
  assert.ok(report.study.summary.observations>=90);
  const manifest=await (await page.request.get(origin+api+'/reports/'+saved.id+'/manifest')).body();
  const file=path.join(output,'synthetic-manifest.json');
  await writeFile(file,manifest);
  execFileSync(process.env.Q_ENGINE_PYTHON,['-m','personal_portfolio','reproduce',file],{cwd:path.join(root,'apps/engine'),windowsHide:true});
  assert.deepEqual(errors, []);
}
try {
  await verify();
  await writeFile(path.join(output,'acceptance.json'), JSON.stringify({synthetic:true, closing_cash:10630, nav:14990, benchmark:15000, restart:true},null,2));
  console.log('Synthetic personal portfolio acceptance passed. '+output);
} catch (error) {
  console.error('Synthetic test diagnostics',webDiagnostics.slice(-2200),await page?.locator('body').innerText({timeout:3000}).catch(()=>''));throw error;
} finally {
  await browser?.close();
  if (site && site.exitCode === null) { const exited=once(site,'exit'); site.kill(); await exited; }
  await stopEngine();
  gateway.closeAllConnections();
  await new Promise(resolve => gateway.close(resolve));
}
