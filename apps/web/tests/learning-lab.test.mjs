import assert from 'node:assert/strict';
import test from 'node:test';
import {concepts, exercises, levels, derivation} from '../lib/flagship/replication-curriculum.ts';
import {readJournal,saveEntry} from '../lib/flagship/learning-records.ts';

test('learning dependencies resolve before use and each exercise identifies a prerequisite',()=>{
  const visited=new Set();
  for(const concept of concepts){
    assert.ok(!visited.has(concept.id));
    for(const parent of concept.prerequisites)assert.ok(visited.has(parent));
    visited.add(concept.id);
  }
  assert.ok(visited.has('put-call-parity'));
  assert.equal(new Set(levels.map(level=>level.id)).size,4);
  for(const ex of exercises){
    assert.ok(visited.has(ex.prerequisite));
    assert.ok(Number.isFinite(ex.answer)&&ex.tolerance>0);
  }
  for(const step of derivation)assert.ok(step.equation.mathml.includes('aria-label='));
});

test('browser journal retains independent entries and ignores unrelated or malformed data',()=>{
  const items=new Map(), storage={get length(){return items.size;},key:i=>[...items.keys()][i],
    getItem:k=>items.get(k),setItem:(k,v)=>items.set(k,v)};
  const id='a'.repeat(64);
  const run={id,kind:'run',time:'2026-01-01T12:00:00Z',prediction:'Spread unchanged',
    terms:{spot:100,strike:100,maturity_years:1,rate:.05,volatility:.4}};
  const note={id:'n',kind:'reflection',time:'2026-01-01T13:00:00Z',job:id,text:'Equal values'};
  saveEntry(storage,run);saveEntry(storage,note);
  storage.setItem('flagship.learning.parity.v1.broken','{');
  storage.setItem('unrelated','{}');
  assert.deepEqual(readJournal(storage),[note,run]);
});
