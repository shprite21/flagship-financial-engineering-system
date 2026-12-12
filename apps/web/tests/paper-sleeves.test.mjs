import test from 'node:test';
import assert from 'node:assert/strict';
import {paperDefaults,switchPaperMode} from '../lib/paper-trading.ts';

function setup(budgets=[65,35]){
  const sleeves=budgets.map((budget,i)=>({strategy:'signal'+i,budget,lookback:20}));
  const original={name:'Test portfolio',adapter:'research',reference:'saved',parameters:{sleeves},output:'targets',budget:1};
  return {...paperDefaults,mode:'combined',strategies:[original]};
}

test('saved research percentages become capital fractions and can be reassembled',()=>{
  for(const budgets of [[65,35],[.65,.35],[33.333,66.667],[100]]){
    const draft=setup(budgets);
    const frozen=structuredClone(draft);
    const funded=switchPaperMode(draft,'funded',draft.strategies);
    assert.deepEqual(draft,frozen);
    assert.equal(funded.strategies.reduce((sum,s)=>sum+s.budget,0),1);
    assert.equal(funded.strategies[0].budget,budgets[0]/budgets.reduce((a,b)=>a+b));
    assert.equal(funded.strategies[0].research_sleeve,'signal0');
    for(const mode of ['combined','strategy'])
      assert.deepEqual(switchPaperMode(funded,mode,draft.strategies),{...draft,mode});
  }
});

test('invalid research totals and zero sleeves cannot become funded strategies',()=>{
  for(const budgets of [[65,30],[0,100],[-1,101],[Infinity,1],[NaN,1]]){
    const draft=setup(budgets);
    assert.throws(()=>switchPaperMode(draft,'funded',draft.strategies),/100%/);
  }
});

test('changing account mode preserves manual edits to the selection',()=>{
  const draft=setup();
  const funded=switchPaperMode(draft,'funded',draft.strategies);
  const [a,b]=funded.strategies;
  for(const strategies of [[],[a],[a,b,b],[a,{...b,reference:'another'}],[a,{...b,adapter:'allocation'}]]){
    assert.deepEqual(switchPaperMode({...funded,strategies},'combined',draft.strategies).strategies,strategies);
  }
});
