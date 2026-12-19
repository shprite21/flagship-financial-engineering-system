import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import test from 'node:test';
import {acceptCapture,captureSubscription} from '../lib/monument.ts';

const instant = '2026-12-16T23:59:59.123456Z';
const marked = '2026-12-16T23:59:59.123457Z';
const plan = '1'.repeat(64), owner = '2'.repeat(64);
const zero = {
  schema_version:1, scope:'research.monument.capture', kind:'snapshot', observed_at:instant,
  cursor:{channel:'3'.repeat(64), source:'4'.repeat(64), sequence:0, head:null},
  changes:[], status:{
    schedule:{state:'idle', stream:null, head:null, heartbeat:null, plan:null, sequence:0,
      retries:0, interruptions:0, total:0, receipts:[], current_source:true, execution:'disabled'},
    supervisor:null,
  },
};
function capture() {
  const initial = structuredClone(zero);
  const data = {cursor:0, delay_ms:0, owner, stream:plan};
  const first = {...data, action:'start', at:instant, previous:plan, receipt:null, seq:1};
  const r = {snapshot:'6'.repeat(64), partition:'7'.repeat(64), cutoff:instant, recorded:marked,
    cycle:'weekly', scenario:'fresh', expected:42, received:42, usable:42, watermark:1};
  const keys = [...new Set([...Object.keys(first),...Object.keys(r)])].sort();
  const hash = step => createHash('sha256').update(JSON.stringify(step, keys)).digest('hex');
  const second = {...data, action:'saved', at:marked, previous:hash(first), receipt:r, seq:2};
  const head = hash(second);
  return {...initial, kind:'delta', observed_at:marked, cursor:{...initial.cursor,sequence:2,head},
    changes:[first,second].map(step=>({event_id:hash(step),step})),status:{
      supervisor:null,
      schedule:{...initial.status.schedule, state:'running', stream:plan, head, heartbeat:marked, sequence:2,
        plan:{schema_version:1, provider:'synthetic-v1', cycles:'all', interval_ms:100, source:plan, worker:owner},
        receipts:[structuredClone(r)],total:10},
    }};
}

test('Snapshot, contiguous suffix, exact duplicate, heartbeat and verified refresh', async () => {
  const start=await acceptCapture(undefined,zero);
  const one=await acceptCapture(start,capture());
  assert.equal(one.status.schedule.receipts.length,1);
  assert.equal(await acceptCapture(one,capture()),one);
  const ping=await acceptCapture(one,{...one,changes:[],kind:'heartbeat'});
  assert.equal(ping.cursor.sequence,2);
  const next=structuredClone(ping);
  next.kind='refresh';
  next.cursor.sequence=next.status.schedule.sequence=67;
  next.cursor.head=next.status.schedule.head='f'.repeat(64);
  assert.equal((await acceptCapture(ping,next)).cursor.sequence,67);
});

test('Missing, swapped, forged, cross-profile and future data never replace the verified prefix',async()=>{
  for (const edit of [
    c=>c.changes.pop(), c=>c.changes.reverse(), c=>c.changes[1].step.owner=plan,
    c=>c.changes[0].step.at=marked, c=>c.changes[1].step.previous=owner,
    c=>c.changes[1].step.seq++, c=>c.changes[1].step.receipt.watermark--,
    c=>c.status.schedule.receipts[0].usable--, c=>c.status.schedule.receipts.push(c.status.schedule.receipts[0]),
    c=>c.scope='account', c=>c.cursor.channel=owner, c=>c.cursor.source=owner, c=>c.observed_at=instant,
    c=>c.status.schedule.execution='enabled', c=>c.status.schedule.extra='unexpected',
    c=>c.kind='refresh', c=>c.kind='snapshot', c=>c.cursor.head=owner,
  ]) {
    const message=capture();
    edit(message);
    await assert.rejects(acceptCapture(zero,message));
  }
  assert.equal(zero.status.schedule.receipts.length,0);
});

test('Heartbeat cannot revise saved receipts, head or clock. Grants are strictly shaped',async()=>{
  const saved=await acceptCapture(zero,capture());
  for (const change of [
    c=>c.status.schedule.receipts[0].expected++, c=>c.cursor.head=c.status.schedule.head=owner,
    c=>c.status.schedule.heartbeat=instant, c=>c.observed_at=instant,
    c=>c.status.schedule.interruptions++, c=>c.status.schedule.retries++, c=>c.status.schedule.state="paused",
  ]) {
    const next=structuredClone(saved);
    next.kind='heartbeat'; next.changes=[]; change(next);
    await assert.rejects(acceptCapture(saved,next));
  }
  assert.equal(captureSubscription.safeParse({frame:zero,grant:owner,ttl_seconds:15}).success,true);
  assert.equal(captureSubscription.safeParse({frame:zero,grant:owner,ttl_seconds:1500}).success,false);
});
