import {test} from 'node:test';
import assert from 'node:assert/strict';
import {correlationExport,defaultStudy,parseCorrelation} from '../lib/monument-correlation.ts';

// Compact shape fixture. Browser and independent export checks use the actual engine.
const anchor={id:'a'.repeat(64),chain:{analysis_ready:true,cutoff:'2026-12-14T05:00:00Z',
  cycle:'weekly',expiry:'2026-12-18T10:00:00Z'}};
function fixture(){
  const request=defaultStudy(anchor.id);
  const make=(n,fn)=>Array.from({length:n},(_,i)=>fn(i));
  const assets=make(50,i=>({symbol:'SIM-'+String(i+1).padStart(2,'0'),sector:'S'+i%5,weight:.02}));
  const grid=scale=>make(50,i=>make(50,j=>scale*(i===j?1:.2)));
  const terms=end=>[anchor.chain.expiry,new Date(end+12*86400000).toISOString(),'2026-12-30T10:00:00Z']
    .map((expiry,j)=>({expiry,interpolated:j===1,coverage:1,observed:50,excluded:[],age_min_ms:200,age_max_ms:400,
      index_iv:[.15,.16,.17],stock_ivs:make(50,()=>[.21,.22,.23]),flags:[],weighted_iv:.22,
      diagonal:.001,cross:.02,denominator:.05,raw:.4,implied:.4,matched_realized:.2,spread:.2,
      bid_scenario:.3,ask_scenario:.5,equal_weight:.4,bid_flags:[],ask_flags:[],equal_flags:[],
      sectors:make(5,i=>({name:'S'+i,weight:.2,average_iv:.22,dispersion:0}))}));
  const frames=make(6,i=>{
    const end=Date.parse(anchor.chain.cutoff)-(5-i)*60000;
    return {start:new Date(end-1200000).toISOString(),end:new Date(end).toISOString(),
      inputs:'c'.repeat(64),terms:terms(end),matrix:{covariance:grid(.0001),correlation:grid(1)},
      risk:{coverage:1,missing:[],reason:null,rank:19,min_eigenvalue:0,variance:.0001,direct_sample_variance:.0001,
        average:.2,diagonal:.00005,cross:.00005,return_dispersion:.01,volatility_dispersion:0,
        stock_sigma:make(50,()=>.01),sectors:make(5,i=>({name:'S'+i,volatility_dispersion:0,return_dispersion:.01}))}};
  });
  return {id:'b'.repeat(64),body:{version:1,classification:'synthetic-atm-proxy',execution:'disabled',signal:'NO SIGNAL',
    source:'d'.repeat(64),request,assets,frames,curve:{lower:-1/49,rho:.4,sigma:.16,
      sensitivity:make(101,j=>[(j/2-1)/49,.25*Math.sqrt(j/100)])}}};
}

test('Validate synthetic study identity, restore path and export boundary',()=>{
  const v=fixture();
  assert.equal(parseCorrelation(v,anchor,v.id).id,v.id);
  assert.equal(parseCorrelation(v,anchor,defaultStudy(anchor.id)).id,v.id);
  assert.equal(correlationExport(v.id),'/integrations/engine/api/research/monument/correlation/'+v.id+'/export');
  assert.throws(()=>correlationExport(v.id+'/export'));
  assert.throws(()=>parseCorrelation(v,anchor,'e'.repeat(64)));
  assert.throws(()=>parseCorrelation(v,anchor,{...v.body.request,stress:'late'}));
  assert.throws(()=>parseCorrelation(v,{...anchor,chain:{...anchor.chain,analysis_ready:false}},v.id));
});

test('Withhold malformed or stale correlation results',()=>{
  for(const edit of [
    b=>b.execution='live', b=>b.request.anchor='c'.repeat(64),b=>b.request.simulation.rho_bp=-205,
    b=>b.assets.reverse(), b=>b.assets[0].weight=.03,b=>b.frames[0].end=anchor.chain.cutoff,
    b=>b.frames[1].matrix.correlation[1][0]=-.8,b=>b.frames[5].matrix=null,b=>b.frames[4].terms[1].expiry=anchor.chain.expiry,
    b=>b.frames[1].terms[0].stock_ivs[5]=null,b=>b.frames[2].terms[0].flags.push('outside_range'),
    b=>b.frames[0].terms[0].spread=.1,b=>b.frames[0].terms[2].observed=49,b=>b.frames[1].terms[1].index_iv.reverse(),
    b=>b.frames[5].terms[2].sectors[4].name='UNKNOWN',b=>b.curve.sensitivity.reverse(),b=>b.curve.sigma=Infinity,
  ]){
    const v=fixture();
    edit(v.body);
    assert.throws(()=>parseCorrelation(v,anchor,v.id),String(edit));
  }
});
