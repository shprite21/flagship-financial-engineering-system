import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE || 'playwright');
const base = 'http://127.0.0.1:' + (process.env.Q21_WEB_PORT || '5273');
const output = new URL('../../../docs/evidence/workstation/', import.meta.url);
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ channel: 'msedge' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  // Record the offline workspace without capturing personal account or market data.
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    const synthetic = url.pathname === '/integrations/market/history' && url.searchParams.get('source') === 'synthetic';
    const backtest = url.pathname === '/integrations/backtests' && route.request().postDataJSON()?.source === 'synthetic';
    if (url.origin === base && (synthetic || backtest)) return route.continue();
    return url.origin === base && !/^\/(api|integrations)(\/|$)/.test(url.pathname) ? route.continue() : route.abort();
  });
  await page.goto(base + '/?page=Overview', { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'Your strategies' }).waitFor();
  const shot = async name => page.screenshot({ path: (await import('node:url')).fileURLToPath(new URL(name + '.png', output)), animations: 'disabled' });
  if (process.argv.includes('--baseline')) {
    await shot('overview-before');
  } else {
    await shot('overview-desktop');
    await page.getByText('Customize workspaces', { exact: true }).click();
    await page.getByRole('checkbox', { name: 'Scanner', exact: true }).check();
    await page.reload();
    await page.getByRole('navigation', { name: 'Pinned workspaces' }).getByRole('button', { name: 'Scanner' }).click();
    await page.goBack();
    await page.getByRole('heading', { name: 'Command center' }).waitFor();
    await page.keyboard.press('Control+k');
    await page.getByPlaceholder('Search pages, symbols, actions...').fill('Settings');
    await page.keyboard.press('Enter');
    await page.getByRole('heading', { name: 'Workspace settings' }).waitFor();
    await page.goBack();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('heading', { name: 'Command center' }).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await shot('overview-mobile');
    await page.setViewportSize({ width: 1440, height: 960 });
    const openPage = name => page.locator('[data-sidebar="menu-button"]').getByText(name, { exact: true }).click();
    await openPage('Data');
    await page.getByLabel('Terminal historical data source').selectOption('synthetic');
    await openPage('Research');
    await page.getByLabel('Chart window').selectOption('20');
    const slider = page.getByRole('slider', { name: 'Inspect session' });
    assert.equal(await slider.getAttribute('max'), '19');
    await slider.focus();
    await slider.press('Home');
    const firstDate = await slider.getAttribute('aria-valuetext');
    await slider.press('ArrowRight');
    assert.notEqual(await slider.getAttribute('aria-valuetext'), firstDate);
    await shot('seeded-history');
    await page.getByRole('button', { name: 'Test a strategy' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Run backtest' }).click();
    await page.getByRole('heading', { name: 'Backtests', exact: true }).waitFor();
    assert.equal(new URL(page.url()).searchParams.get('page'), 'Backtests');
  }
} finally {
  await browser.close();
}


