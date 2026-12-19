// Run the real Evidence Workspace against the local ASGI test transport.
import assert from 'node:assert/strict';
import {execFileSync, spawn} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdtemp, readdir, readFile, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {createInterface} from 'node:readline';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const engine = path.join(root, 'apps/engine'), web = path.join(root, 'apps/web');
const requireWeb = createRequire(path.join(web, 'package.json'));
const {build} = requireWeb('esbuild');
const {chromium} = requireWeb(process.env.Q_PLAYWRIGHT_MODULE || 'playwright');
const python = process.env.Q_ENGINE_PYTHON ||
  path.join(engine, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const output = await mkdtemp(path.join(tmpdir(), 'fes-entropy-workbench-'));
const cssDir = path.join(web, 'dist/client/_next/static/css');
const cssName = (await readdir(cssDir)).find(n => /^index\..*\.css$/.test(n));
assert.ok(cssName, 'Build the FES frontend before running the responsive check');
const css = await readFile(path.join(cssDir, cssName), 'utf8');
const entry = "import {createRoot} from 'react-dom/client';" +
  "import EvidenceWorkspace from './components/flagship/evidence-workspace';" +
  "createRoot(document.querySelector('main')).render(<EvidenceWorkspace initial='Advanced research'/>);";
const js = (await build({stdin: {contents: entry, resolveDir: web, loader: 'tsx'}, absWorkingDir: web,
  bundle: true, write: false, jsx: 'automatic', define: {'process.env.NODE_ENV': '"production"'},
  loader: {'.css': 'empty'}})).outputFiles[0].text;
const proc = spawn(python, ['-u', '-B', '-m', 'scripts.workbench_test_transport'], {
  cwd: engine, stdio: ['pipe', 'pipe', 'inherit'], env: {...process.env,
    Q_FLAGSHIP_DATA: path.join(output, 'research'),
    Q_PAPER_DATA: path.join(output, 'paper'),
    Q_PERSONAL_DATA: path.join(output, 'personal'), PYTHONIOENCODING: 'utf-8',
  },
});
const requests = new Map();
let sequence = 0;
createInterface({input: proc.stdout}).on('line', line => {
  const response = JSON.parse(line);
  requests.get(response.id)?.(response);
  requests.delete(response.id);
});
proc.on('exit', () => {
  for (const resolve of requests.values()) resolve({status: 503, body: '{"detail":"Test transport exited"}'});
  requests.clear();
});
function request(method, url, body = null) {
  return new Promise(resolve => {
    const id = ++sequence;
    requests.set(id, resolve);
    proc.stdin.write(JSON.stringify({id, method, path: url, body}) + '\n');
  });
}
let browser;
try {
  browser = await chromium.launch({
    ...(process.env.Q_E2E_BROWSER_PATH ? {executablePath: process.env.Q_E2E_BROWSER_PATH}
      : {channel: process.env.Q_E2E_BROWSER_CHANNEL || 'chrome'}),
    args: ['--disable-crash-reporter', '--disable-crashpad-for-testing', '--no-sandbox', '--disable-dev-shm-usage'],
  });
  const page = await browser.newPage({viewport: {width: 1280, height: 870}, reducedMotion: 'reduce'});
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  page.setDefaultTimeout(45000);
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url());
    if (url.hostname !== 'research.example.invalid') return route.abort();
    if (url.pathname === '/') return route.fulfill({contentType: 'text/html', body:
      '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/app.css"><main class="main-workspace"></main><script defer src="/app.js"></script></html>'});
    if (url.pathname === '/app.css') return route.fulfill({contentType: 'text/css', body: css});
    if (url.pathname === '/app.js') return route.fulfill({contentType: 'application/javascript', body: js});
    const prefix = '/integrations/engine';
    if (!url.pathname.startsWith(prefix + '/api/evidence/')) return route.abort();
    const result = await request(req.method(), url.pathname.slice(prefix.length) + url.search, req.postData());
    return route.fulfill({status: result.status, contentType: 'application/json', body: result.body});
  });
  await page.goto('https://research.example.invalid/', {waitUntil: 'commit'});
  await page.getByLabel('Research action').selectOption('entropy-stoplight');
  const run = page.getByRole('button', {name: 'Run adaptive entropy stoplight', exact: true});
  const panel = page.getByRole('region', {name: 'Synthetic entropy stoplight'});
  await run.click();
  await panel.getByText('Green', {exact: true}).waitFor();
  await panel.getByText(/Synthetic diagnostic only/).waitFor();
  const href = await page.getByRole('link', {name: 'Export complete evidence'}).getAttribute('href');
  const artifactPath = new URL(href, page.url()).pathname.slice('/integrations/engine'.length);
  const encoded = await request('GET', artifactPath);
  assert.equal(encoded.status, 200);
  const record = JSON.parse(encoded.body);
  assert.equal(record.execution, 'disabled');
  assert.equal(record.results['Entropy stoplight'].metrics.last_date, '2002-01-25');
  await writeFile(path.join(output, 'entropy.json'), encoded.body);
  const replay = JSON.parse(execFileSync(python, ['-B', '-m', 'qresearch.replay', path.join(output, 'entropy.json')],
    {cwd: engine, encoding: 'utf8'}));
  assert.equal(replay.exact, true);
  await panel.scrollIntoViewIfNeeded();
  await panel.screenshot({path: path.join(output, 'desktop.png')});
  await page.setViewportSize({width: 390, height: 844});
  await page.getByText('Advanced specification · JSON', {exact: true}).click();
  const specification = page.getByLabel('Research specification JSON');
  await specification.fill(JSON.stringify({green_enter_percentile: .80}));
  await run.click();
  await page.getByRole('alert').filter({hasText: /Percentiles must increase/}).waitFor();
  await specification.fill(JSON.stringify({observations: 80}));
  await run.click();
  await panel.getByText('Warming', {exact: true}).waitFor();
  await panel.getByText(/No eligibility assessment/).waitFor();
  assert.ok(await panel.evaluate(el => el.scrollWidth <= el.clientWidth &&
    el.getBoundingClientRect().right <= innerWidth + 1));
  await panel.screenshot({path: path.join(output, 'mobile.png')});
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({verified: true, exportedReplayExact: true,
    desktop: 'green', mobile: 'warming', invalidThresholdRecovery: true, execution: record.execution, output}));
} finally {
  await browser?.close();
  proc.stdin.end();
}
