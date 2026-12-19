import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {reportUrl,reportsThrough,verifyCoverage} from '../lib/monument.ts';

const get = async name => JSON.parse(await readFile(new URL('../../engine/monument/'+name,import.meta.url),'utf8'));
const full = await get('nifty-reports-v1.json');
const history = await get('nifty-receipts-v1.json');

test('Releases agree at all receipt instants, independently of trading session order',async()=>{
  const archive = await verifyCoverage(full,history);
  assert.deepEqual(reportsThrough(archive,-1),[]);
  for (const [i,p] of history.points.entries()) {
    const rows = reportsThrough(archive,i);
    assert.equal(rows.length,p.sessions);
    assert.equal(rows.flatMap(r=>r.expiries).reduce((n,x)=>n+x.calls+x.puts,0),p.options);
    assert.equal(rows.flatMap(r=>r.futures).length,p.futures);
    assert.ok(rows.every(r=>r.received <= p.through));
    assert.ok(reportUrl(p.through).endsWith('/coverage/as-of/'+p.through));
  }
  assert.equal(reportsThrough(archive,0)[0].session,'2026-09-02');
  assert.ok(reportsThrough(archive,69).every(r=>!r.session.startsWith('2026-08')));
  assert.equal(reportsThrough(archive,90)[0].session,'2026-08-03');
});

test('Reject swapped, changed and incompatible archives before exposing counts',async()=>{
  const copy = structuredClone(full);
  copy.reports[0].received = '2026-08-03T00:00:00Z';
  await assert.rejects(verifyCoverage(copy,history));
  const revised = structuredClone(history);
  revised.points[8].reused_tokens--;
  await assert.rejects(verifyCoverage(full,revised));
  await assert.rejects(verifyCoverage(full,{...history,points:history.points.slice(1)}));
  await assert.rejects(verifyCoverage(full,{...history,execution:'enabled'}));
  assert.throws(()=>reportUrl('2026-01-01?raw=1'));
});
