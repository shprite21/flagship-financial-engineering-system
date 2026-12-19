import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseStudy,surfaceExport} from '../lib/monument-surface.ts';

// Transport fixture only. The Python study tests check the numerical fit.
function sample(){
  const grid=Array.from({length:51},(_,i)=>(i-25)/1000);
  const cutoff='2026-12-01T00:00:00Z';
  const slices=Array.from({length:9},(_,i)=>({
    share:i/8,expiry:new Date(Date.parse(cutoff)+(i+1)*86400000).toISOString(),years:(i+1)/365,forward:100,
    domain:[-.02,.02],iv:grid.map(k=>Math.abs(k)>.02?null:.2),atm:.2,move_points:3,
    call25:null,put25:.21,reversal:null,butterfly:null,violations:[],
  }));
  const fits=['weekly','monthly'].map((cycle,idx)=>{
    const nodes=Array.from({length:42},(_,i)=>{
      const j=Math.floor(i/2), holdout=j%4===2;
      return {contract:'TEST-'+idx+'-'+i,side:i%2?'PE':'CE',strike:90+j,k:(j-10)/500,
        bid:1,mid:2,ask:3,size_lots:2,bid_iv:.19,mid_iv:.2,ask_iv:.21,
        holdout,weight:holdout?0:1/32,fitted_iv:.201,fitted_price:2.01,residual:.01,
        atm_sensitivity:holdout?0:.1,parity_low:-2,parity_high:2,parity_target:1,violations:[]};
    });
    const sl=slices[idx*8];
    return {snapshot:(idx?'c':'a').repeat(64),cycle,expiry:sl.expiry,years:sl.years,forward:100,
      discount:1,domain:[-.02,.02],coefficients:[.1,0,0],condition:5,objective:0,
      test_rmse:.01,bid_stress:.19,ask_stress:.21,nodes};
  });
  const report={cutoff,spot:100,rate:0,dividend:0,fits,grid,slices,min_calendar_change:.001,min_calendar_k:0,flags:[]};
  const data={id:'d'.repeat(64),anchor:fits[0].snapshot,classification:'synthetic-fit',execution:'disabled',
    schema_version:1,source:'b'.repeat(64),report};
  const anchor={id:data.anchor,chain:{cycle:'weekly',expiry:fits[0].expiry,cutoff,analysis_ready:true,
    spot:{value:100},rate:0,dividend:0,legs:fits[0].nodes.map(n=>({
      instrument:{contract:n.contract,strike:n.strike,side:n.side,lot:50},mid:n.mid,
      quote:{bid:n.bid,ask:n.ask,bid_size:100,ask_size:100},
      bid_fit:{iv:n.bid_iv},mid_fit:{iv:n.mid_iv},ask_fit:{iv:n.ask_iv},
    }))}};
  return {data,anchor};
}

test('volatility study binds a complete selected book to its two expiry slices',()=>{
  const {data,anchor}=sample();
  assert.deepEqual(parseStudy(data,anchor),data);
  assert.equal(surfaceExport(data.id),'/integrations/engine/api/research/monument/surfaces/'+data.id+'/export');
  assert.throws(()=>surfaceExport('../orders'));
  anchor.chain.analysis_ready=false;
  assert.throws(()=>parseStudy(data,anchor));
});

test('reject unrelated books, leaked test quotes, changed identities and broken warnings',()=>{
  for(const alter of [
    d=>{d.execution='enabled';},d=>{d.anchor='0'.repeat(64);},d=>{d.report.fits[1].snapshot=d.anchor;},
    d=>{d.report.fits[0].nodes[4].weight=.01;},d=>{d.report.fits[1].nodes[0].contract='TEST-0-0';},
    d=>{d.report.fits[0].nodes[0].bid=1.5;},d=>{d.report.fits[0].nodes[3].residual=.02;},
    d=>{d.report.fits[1].nodes[5].violations=['parity'];},d=>{d.report.min_calendar_change=-.01;},
    d=>{d.report.fits[1].nodes[4].atm_sensitivity=.1;},d=>{d.report.flags=['calendar'];},
  ]){
    const {data,anchor}=sample();
    alter(data);
    assert.throws(()=>parseStudy(data,anchor));
  }
});

test('reject extrapolation, partial risk reversal, changed domain and drifted clocks',()=>{
  for(const alter of [
    s=>{s.iv[0]=.21;},s=>{s.reversal=.01;},s=>{s.iv[26]=null;},s=>{s.share=1;},
    s=>{s.expiry='2026-12-05T15:00:00Z';},s=>{s.years=.3;},s=>{s.domain=[-.02,.021];},
  ]){
    const {data,anchor}=sample();
    alter(data.report.slices[4]);
    assert.throws(()=>parseStudy(data,anchor));
  }
});
