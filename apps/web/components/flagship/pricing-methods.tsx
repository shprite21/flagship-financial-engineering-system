import {useState} from 'react';
import {evidenceApi,evidenceBase} from '@/lib/flagship/evidence-api';
import {displayNumber as fmt,type Terms} from '@/lib/flagship/learning-records';
import {useEvidenceJob} from '@/lib/flagship/use-evidence-job';
import {ScientificGrid} from './scientific-grid';

type Study={configuration:Terms & {steps:number;pairs:number;seed:number;option_type:string};results:{Convergence:{
  metrics:{price:number;control_price:number;control_se:number;antithetic_price:number;antithetic_se:number};
  refinements:{steps:number;binomial:number;trinomial:number;implicit_pde:number;pde_error:number;american:number}[]}}};

export function PricingMethods({terms}:{terms:Terms}) {
  const [option,setOption]=useState('call'),[steps,setSteps]=useState('128'),[pairs,setPairs]=useState('8192'),[seed,setSeed]=useState('1729');
  const [jobId,setJobId]=useState(''),[submitting,setSubmitting]=useState(false),[failure,setFailure]=useState('');
  const [retry,setRetry]=useState(0);
  const job=useEvidenceJob<Study>(jobId,'option-methods',retry);
  const busy=submitting || !!jobId&&!job.error&&!job.result;
  const unsupported=terms.maturity_years<=0||terms.maturity_years>5||terms.volatility<=0||terms.volatility>1;
  const study=job.result?.artifact,data=study?.results.Convergence;
  async function run(){
    setFailure('');setSubmitting(true);
    try{
      const result=await evidenceApi<{id:string}>('/actions/option-methods',{...terms,option_type:option,steps:Number(steps),pairs:Number(pairs),seed:Number(seed)});
      setJobId(result.id);
    }catch(e){setFailure(e instanceof Error?e.message:'Unable to submit comparison.');}
    finally{setSubmitting(false);}
  }
  return <section className="learn-panel"><details><summary>Compare analytical and numerical prices</summary>
    <h2>Price one leg independently</h2><p>Use the displayed experiment’s contract terms. Compare two lattices and an implicit PDE as their grids refine. A seeded Monte Carlo run estimates sampling uncertainty.</p>
    {unsupported&&<p>The comparison engine requires 0 &lt; maturity ≤ 5 years and 0 &lt; volatility ≤ 100%. Run a replication experiment inside these limits first.</p>}
    <form onSubmit={e=>{e.preventDefault();void run();}}><fieldset className="method-controls" disabled={busy||unsupported}>
      <label>Option leg<select value={option} onChange={e=>setOption(e.target.value)}><option value="call">Call</option><option value="put">Put</option></select></label>
      <label>Finest grid steps<input type="number" min={16} max={512} required step={1} value={steps} onChange={e=>setSteps(e.target.value)}/></label>
      <label>Antithetic pairs<input type="number" min={256} max={100000} required step={1} value={pairs} onChange={e=>setPairs(e.target.value)}/></label>
      <label>Simulation seed<input type="number" min={0} max={4294967295} required step={1} value={seed} onChange={e=>setSeed(e.target.value)}/></label>
      <button className="learn-primary" type="submit">Run pricing comparison</button></fieldset></form>
    <p aria-live="polite">{submitting?'Submitting comparison':job.status}</p>
    {(failure||job.error)&&<p role="alert">{failure||job.error} {job.error&&<button onClick={()=>setRetry(v=>v+1)}>Read job again</button>}</p>}
    {data&&study&&<><h3>Pricing comparison result</h3>
      <p>Frozen {study.configuration.option_type} · S {study.configuration.spot} · K {study.configuration.strike} · τ {study.configuration.maturity_years} years · r {fmt(100*study.configuration.rate)}% · σ {fmt(100*study.configuration.volatility)}% · seed {study.configuration.seed} · {study.configuration.pairs} evaluation pairs</p>
      <ScientificGrid rows={data.refinements} caption="European price refinement in currency per share" filename="pricing-refinements.csv"
        columns={[[ 'steps','Steps' ],['binomial','Binomial'],['trinomial','Trinomial'],['implicit_pde','Implicit PDE'],['pde_error','PDE − analytical']]}/>
      <p>Analytical price {fmt(data.metrics.price,6)}. Antithetic estimate {fmt(data.metrics.antithetic_price,6)} (SE {fmt(data.metrics.antithetic_se,6)}). With the discounted share as a control variate, the estimate is {fmt(data.metrics.control_price,6)} (SE {fmt(data.metrics.control_se,6)}).</p>
      <p>The European lattice and PDE errors measure discretization. Monte Carlo standard errors use independent pair means and measure sampling uncertainty.</p>
      <a className="learn-link" href={evidenceBase+'/artifacts/quant_result/'+job.result!.id+'/export'}>Download pricing comparison</a></>}
  </details></section>;
}

