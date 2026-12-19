import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';

export async function verifyPersistence(page, output) {
  const asset = '**/persistence-*.json';
  const panel = page.getByRole('region', { name: 'Momentum decision replay' });
  const session = panel.getByLabel('Synthetic session');
  const instrument = panel.getByLabel('Instrument');
  const costs = panel.getByLabel('Commission + slippage');
  const save = panel.getByRole('button', {name: 'Download both excerpts'});
  const open = panel.getByRole('button', {name: 'Inspect synthetic decisions'});
  const retry = panel.getByRole('button', {name: 'Retry verification'});
  const faults = [];
  for (const [i, response] of [{status: 503}, {status: 200, body: '{"execution":"disabled"}'}].entries()) {
    await page.route(asset, route => route.fulfill(response), {times: 1});
    await (i === 0 ? open : retry).click();
    await panel.getByRole('alert').waitFor();
    assert.equal(await save.count(), 0);
    assert.equal(await session.count(), 0);
    faults.push(response.status);
  }
  await retry.focus();
  await retry.press('Enter');
  await session.waitFor();
  assert.equal(await session.inputValue(), '170');
  assert.equal(await session.locator('option').count(), 12);
  assert.equal(await instrument.locator('option').count(), 10);
  for (const width of [1440, 1024, 390]) {
    await page.setViewportSize({width, height: 900});
    await costs.selectOption('ordinary');
    await instrument.selectOption('0');
    await session.selectOption('147');
    await panel.getByText(/Waiting for history/).waitFor();
    assert.equal(await panel.locator('dd.positive,dd.negative').count(), 0);
    await session.selectOption('148');
    await panel.getByText('6 of 6').waitFor();
    assert.equal(await panel.locator('dd.positive').count(), 1);
    await instrument.selectOption('6');
    assert.equal(await panel.locator('dd.negative').count(), 1);
    await instrument.selectOption('8');
    assert.equal(await panel.locator('dd.positive,dd.negative').count(), 0);
    await instrument.selectOption('0');
    await session.selectOption('169');
    await panel.getByText(/Waiting for history/).waitFor();
    await session.selectOption('170');
    await panel.getByText(/BUY 60 requested/).waitFor();
    await panel.getByText('0.5343×').waitFor();
    await session.selectOption('171');
    await panel.getByText(/BUY 15 at ₹148.72/).waitFor();
    await panel.getByText(/218 simulated fills/).waitFor();
    if (width === 390) {
      await panel.evaluate(el => el.scrollIntoView({block: 'start', behavior: 'instant'}));
      await page.screenshot({path: path.join(output, 'opening-390.png')});
    } else {
      await panel.screenshot({path: path.join(output, 'opening-' + width + '.png')});
    }
    await instrument.selectOption('1');
    await session.selectOption('189');
    await panel.getByText('104 · 52 locked').waitFor();
    await costs.selectOption('triple');
    await panel.getByText(/224 simulated fills/).waitFor();
    await panel.locator('summary').click();
    assert.ok(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1 &&
      el.getBoundingClientRect().right <= innerWidth + 1));
    if (width === 390) {
      await panel.locator('dl').evaluate(el => el.scrollIntoView({block: 'start', behavior: 'instant'}));
      await page.screenshot({path: path.join(output, 'locked-390.png')});
      await save.evaluate(el => el.scrollIntoView({block: 'center', behavior: 'instant'}));
      await save.click({trial: true});
      await page.screenshot({path: path.join(output, 'export-390.png')});
    } else {
      await panel.screenshot({path: path.join(output, 'locked-' + width + '.png')});
    }
    await panel.locator('summary').click();
    await session.selectOption('235');
    await panel.getByText(/End of tape/).waitFor();
  }
  const pending = page.waitForEvent('download');
  await save.click();
  const download = await pending;
  const dest = path.join(output, 'persistence.json');
  await download.saveAs(dest);
  const bytes = await readFile(dest);
  const hash = createHash('sha256').update(bytes).digest('hex');
  assert.equal(hash, '8d8e5f328939e49b564bdb905fb676c33d252eeb24a75b2665fe8d0daf3d3ad4');
  const evidence = JSON.parse(bytes);
  assert.equal(evidence.execution, 'disabled');
  await writeFile(path.join(output, 'persistence-checks.json'), JSON.stringify({
    browser: page.context().browser().version(), widths: [1440,1024,390],
    hash, faults, run: evidence.run_id, filename: download.suggestedFilename(),
  }, null, 2));
}
