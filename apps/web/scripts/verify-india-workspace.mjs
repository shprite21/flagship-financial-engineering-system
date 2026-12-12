import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)(process.env.Q_PLAYWRIGHT_MODULE || 'playwright');
const base = 'http://127.0.0.1:' + (process.env.Q21_WEB_PORT || '5273');
const browser = await chromium.launch({ channel: 'msedge' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const endpoint = '**/integrations/engine/api/research/india';
  await page.route(endpoint, route => route.fulfill({
    status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Research service unavailable' }),
  }));
  await page.goto(base + '/?page=India%20manual%20trading');
  await page.getByRole('alert').filter({ hasText: 'Research service unavailable' }).waitFor();
  await page.unroute(endpoint);
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await page.getByRole('cell', { name: 'momentum', exact: true }).waitFor({ timeout: 90000 });
  await page.getByRole('button', { name: 'Check current signals' }).click();
  await page.getByText('Research artifact is not eligible for live manual tickets', { exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: 'Prepare manual ticket' }).count(), 0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Page overflows at ' + width);
  }
  console.log('FES India workspace passed: service recovery, measured comparison, blocked tickets and desktop/mobile widths.');
} finally {
  await browser.close();
}
