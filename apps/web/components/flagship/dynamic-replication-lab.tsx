'use client';

import {useEffect, useState} from 'react';
import {evidenceApi, evidenceBase} from '@/lib/flagship/evidence-api';
import {displayNumber as fmt} from '@/lib/flagship/learning-records';
import {useEvidenceJob} from '@/lib/flagship/use-evidence-job';

const lesson = 'dynamic-replication-v1';
const action = 'dynamic-replication-lab';
const storageKey = 'flagship.learning.' + lesson;
const defaults = {
  spot:100, strike:100, maturity_years:1, rate:5, model_volatility:20, realized_volatility:20,
  hedge_cost_bps:10, paths:4096, seed:1729
};
type Field = keyof typeof defaults;
type Draft = Record<Field, string> & {option_type:'call'|'put'};
const fields: ReadonlyArray<readonly [Field, string, number, number, number, string]> = [
  ['spot','Spot',.01,10000,1,'any'], ['strike','Strike',.01,10000,1,'any'],
  ['maturity_years','Tenor in years',1/252,1,1,'any'], ['rate','Funding rate (%)',-10,15,100,'any'],
  ['model_volatility','Hedge model volatility (%)',1,100,100,'any'],
  ['realized_volatility','Realized path volatility (%)',0,100,100,'any'],
  ['hedge_cost_bps','One-way cost (bp)',0,100,1,'any'],
  ['paths','Independent paths',256,16384,1,'1'], ['seed','PCG64 seed',0,4294967295,1,'1']
];
type Run = {id:string; time:string; prediction:string; draft:Draft};
type Attempt = {time:string; delta:number; cash:number; correct:boolean; hint:boolean; solutionVisible:boolean};
type Notebook = {schema:string; runs:Run[]; attempts:Attempt[]; notes:{job:string; time:string; text:string}[];
  guidance:{hint:boolean; solutionVisible:boolean}};
const empty = ():Notebook => ({schema:lesson,runs:[],attempts:[],notes:[],guidance:{hint:false,solutionVisible:false}});
type Tree = {
  down_spot:number; up_spot:number; down_payoff:number; up_payoff:number; price:number;
  delta:number; cash:number; funding_growth:number; price_residual:number;
  up_residual:number; down_residual:number; up_risk_neutral_weight:number;
};
type Cadence = {
  hedges_before_expiry:number; mean_error:number; mean_error_ci95:[number,number]; error_rmse:number;
  no_cost_rmse:number; error_p05:number; error_p95:number; mean_drag_at_expiry:number;
  paired_mean_ci95_vs_one:[number,number];
};
type Artifact = {
  results:{
    'One-period replication':{metrics:Tree};
    'Worked exercise':{metrics:Tree};
    'Discrete hedge':{metrics:{
      opening_model_premium:number; analytic_price_at_realized_vol:number; terminal_payoff_pv:number;
      terminal_payoff_pv_ci95:[number,number]; paths:number;
    }; cadence:Cadence[]};
  };
  limitations:string[];
  code:{source_hashes:Record<string,string>};
};

function preset(name:string):Draft {
  const values={...defaults};
  if(name==='frictionless')values.hedge_cost_bps=0;
  if(name==='mismatch')values.realized_volatility=35;
  return {...Object.fromEntries(Object.entries(values).map(([key,value])=>[key,String(value)])),option_type:'call'} as Draft;
}
function parseNotebook(raw:string|null):Notebook {
  const journal=JSON.parse(raw||'null');
  if(journal?.schema!==lesson || !Array.isArray(journal.runs) ||
     !Array.isArray(journal.attempts) || !Array.isArray(journal.notes))return empty();
  return {
    schema:lesson,
    guidance:{hint:journal.guidance?.hint===true,solutionVisible:journal.guidance?.solutionVisible===true},
    runs:journal.runs.filter((r:Run)=>r&&typeof r.id==='string'&&/^[a-f0-9]{64}$/.test(r.id)&&
      typeof r.prediction==='string'&&r.draft&&(['call','put'].includes(r.draft.option_type))&&
      fields.every(([key])=>typeof r.draft[key]==='string')&&Number.isFinite(Date.parse(r.time))),
    attempts:journal.attempts.filter((a:Attempt)=>a&&Number.isFinite(Date.parse(a.time))&&Number.isFinite(a.delta)&&
      Number.isFinite(a.cash)&&[a.correct,a.hint,a.solutionVisible].every(x=>typeof x==='boolean')),
    notes:journal.notes.filter((n:Notebook['notes'][number])=>n&&typeof n.job==='string'&&
      typeof n.text==='string'&&Number.isFinite(Date.parse(n.time)))
  };
}
const ci=(limits:[number,number])=>limits.map(n=>fmt(n,6)).join(' to ');
const errorText=(error:unknown)=>error instanceof Error?error.message:'Research request failed.';
const sameDraft=(a:Draft,b:Draft)=>a.option_type===b.option_type&&fields.every(([key])=>a[key]===b[key]);

function HedgePlot({rows}:{rows:Cadence[]}) {
  const top=Math.max(1e-12,...rows.flatMap(r=>[r.error_rmse,r.no_cost_rmse]));
  const x=(index:number)=>48+index*111;
  const y=(n:number)=>144-110*n/top;
  const lines=[{label:'Before costs',color:'#85b9ff',key:'no_cost_rmse'},
    {label:'After costs',color:'#d2a2ff',key:'error_rmse'}] as const;
  return <figure>
    <svg role="img" aria-label="Terminal error RMSE by hedge frequency; exact values are in the table"
      viewBox="0 0 425 171" style={{width:'100%',maxWidth:700}}>
      <path d="M48 24V144H390" fill="none" stroke="#60758c"/>
      <text x={3} y={37} fill="#c3d0dc" fontSize={11}>{fmt(top,3)}</text>
      <text x={22} y={148} fill="#c3d0dc" fontSize={11}>0</text>
      {rows.map((r,i)=><text key={i} x={x(i)} y={163} textAnchor="middle" fill="#c3d0dc" fontSize={11}>
        {r.hedges_before_expiry}</text>)}
      {lines.map(l=><g key={l.key}>
        <polyline points={rows.map((r,i)=>x(i)+','+y(r[l.key])).join(' ')} stroke={l.color} fill="none" strokeWidth={2}/>
        {rows.map((r,i)=><circle key={i} cx={x(i)} cy={y(r[l.key])} r={4} fill={l.color}/>)}
      </g>)}
    </svg>
    <figcaption className="learn-legend">{lines.map(l=><span key={l.key}><i style={{background:l.color}}/>{l.label}</span>)}</figcaption>
  </figure>;
}

export function DynamicReplicationLab({back}:{back:()=>void}) {
  const [draft,setDraft]=useState(()=>preset('costed'));
  const [prediction,setPrediction]=useState(''),[note,setNote]=useState('');
  const [journal,setJournal]=useState<Notebook>(empty);
  const [run,setRun]=useState<Run>(),[revision,setRevision]=useState(0);
  const [submitting,setSubmitting]=useState(false),[cancelling,setCancelling]=useState(false);
  const [error,setError]=useState(''),[storageError,setStorageError]=useState('');
  const [delta,setDelta]=useState(''),[cash,setCash]=useState('');
  const [hint,setHint]=useState(false),[reveal,setReveal]=useState(false);
  const [attempt,setAttempt]=useState<Attempt>();
  const job=useEvidenceJob<Artifact>(run?.id,action,revision);
  useEffect(()=>{
    try {
      const saved=parseNotebook(localStorage.getItem(storageKey));
      setJournal(saved);
      setHint(saved.guidance.hint||saved.attempts.some(a=>a.hint));
      setReveal(saved.guidance.solutionVisible||saved.attempts.some(a=>a.solutionVisible));
      setAttempt(saved.attempts[0]);
      const mostRecent=saved.runs[0];
      if(mostRecent){setRun(mostRecent);setDraft(mostRecent.draft);setPrediction(mostRecent.prediction);}
    } catch {setStorageError('Browser storage could not be read. You can still use the lab.');}
  },[]);
  const save=(next:Notebook)=>{
    setJournal(next);
    try {localStorage.setItem(storageKey,JSON.stringify(next));}
    catch {setStorageError('This browser could not save your notebook. Export it before leaving.');}
  };
  const restore=(previous:Run)=>{
    setError('');setNote('');setRun(previous);setDraft(previous.draft);
    setPrediction(previous.prediction);setRevision(r=>r+1);
  };
  const busy=submitting||!!(run&&!job.result&&!job.error);
  const result=job.result?.artifact;
  const worked=result?.results['Worked exercise'].metrics;
  async function start(){
    setError('');setSubmitting(true);
    try {
      const payload:Record<string,number|string>={option_type:draft.option_type};
      for(const [key,label,min,max,scale,step] of fields) {
        const n=Number(draft[key]);
        if(!draft[key].trim()||!Number.isFinite(n)||n<min||n>max||(step==='1'&&!Number.isInteger(n)))throw new Error('Check '+label+'.');
        payload[key]=n/scale;
      }
      const saved=await evidenceApi<{kind:string;id:string}>('/actions/'+action,payload);
      if(saved.kind!=='job'||!/^[a-f0-9]{64}$/.test(saved.id))throw new Error('No research job was returned.');
      const item={id:saved.id,time:new Date().toISOString(),prediction:prediction.trim(),draft:{...draft}};
      save({...journal,runs:[item,...journal.runs.filter(r=>r.id!==item.id)]});
      restore(item);
    }catch(e){setError(errorText(e));}
    finally{setSubmitting(false);}
  }
  async function cancel(){
    if(!run)return;
    setCancelling(true);
    try {await evidenceApi('/actions/cancel',{id:run.id});}
    catch(e){setError(errorText(e));}
    finally{setCancelling(false);}
  }
  function check(){
    if(!worked||!delta.trim()||!cash.trim())return;
    const d=Number(delta), b=Number(cash);
    if(!Number.isFinite(d)||!Number.isFinite(b))return;
    const row={time:new Date().toISOString(),delta:d,cash:b,
      correct:Math.abs(d-worked.delta)<=.0005&&Math.abs(b-worked.cash)<=.005,
      hint,solutionVisible:reveal};
    setAttempt(row);save({...journal,attempts:[row,...journal.attempts]});
  }
  function exportNotebook(){
    const url=URL.createObjectURL(new Blob([JSON.stringify(journal,null,2)],{type:'application/json'}));
    const a=document.createElement('a');a.href=url;a.download=lesson+'-notebook.json';a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <article className="learning-lab">
    <button className="learn-link" onClick={back}>Return to put–call parity</button>
    <header className="learn-head"><div><div className="learn-kicker"><span/>Learning lab <b>/</b> Derivatives</div>
      <h1>Dynamic replication</h1><p>Replicate both outcomes in a two-state market, then measure what changes when a hedge is discrete and costs money.</p></div></header>
    {storageError&&<p className="learn-error" role="alert">{storageError}</p>}
    <section className="learn-panel"><h2>From two state payoffs to a hedge</h2>
      <p>Put–call parity matches two static portfolios. Here, solve for the share position Δ and today’s funding cash B that match one option in both possible terminal states.</p>
      <details><summary>Derive the two-state hedge</summary>
        <p className="learn-math">Δ S<sub>u</sub> + B R = V<sub>u</sub><br/>Δ S<sub>d</sub> + B R = V<sub>d</sub></p>
        <p>Subtract the second equation from the first: Δ = (V<sub>u</sub> − V<sub>d</sub>)/(S<sub>u</sub> − S<sub>d</sub>). Then B = (V<sub>d</sub> − Δ S<sub>d</sub>)/R, with R = exp(rT). Negative cash means borrowing. Today’s replicating value is Δ S<sub>0</sub> + B.</p>
        <p>For no arbitrage the stock’s funding-adjusted spot must lie strictly between the two terminal stock prices. This exact two-state argument does not replicate all terminal values in GBM.</p>
      </details>
      <details><summary>Connect the model to a discrete hedge</summary>
        <p>In continuous theory the BSM delta changes with spot and remaining time. In the experiment a short option funds a stock hedge rebalanced only at scheduled nodes. The stock cost is deducted from cash, cash earns the funding rate, and the hedge is liquidated before the terminal option cash flow is subtracted.</p>
        <p>Finer hedges can reduce discretization error but increase stock turnover. Mismatched volatility may leave an error even with frequent hedging. No result here is a quoted trade or investment recommendation.</p>
      </details>
    </section>
    <div className="learn-grid"><div>
      <section className="learn-panel plot-panel"><h2>Matched-path hedge experiment</h2>
        {!result&&<p>Submit a synthetic experiment to compare one, four, sixteen and sixty-four hedge decisions on the same paths. The final liquidation is not counted as a hedge decision.</p>}
        {result&&(()=>{const tree=result.results['One-period replication'].metrics, hedge=result.results['Discrete hedge'];
          return <>
            <p>{hedge.metrics.paths.toLocaleString()} independent simulated paths. All currency values are per underlying unit. Opening theoretical premium: {fmt(hedge.metrics.opening_model_premium,6)}.</p>
            <HedgePlot rows={hedge.cadence}/>
            <div className="learn-grid-scroll"><table><caption>Terminal errors and stock hedge costs per unit</caption>
              <thead><tr><th scope="col">Decisions</th><th scope="col">RMSE before costs</th><th scope="col">RMSE after costs</th>
                <th scope="col">Mean cost at expiry</th><th scope="col">Mean error (95% MC interval)</th>
                <th scope="col">Error P05 / P95</th><th scope="col">Paired mean change vs one (95% MC interval)</th></tr></thead>
              <tbody>{hedge.cadence.map(r=><tr key={r.hedges_before_expiry}><th scope="row">{r.hedges_before_expiry}</th>
                <td>{fmt(r.no_cost_rmse,6)}</td><td>{fmt(r.error_rmse,6)}</td><td>{fmt(r.mean_drag_at_expiry,6)}</td>
                <td>{fmt(r.mean_error,6)} ({ci(r.mean_error_ci95)})</td>
                <td>{fmt(r.error_p05,6)} / {fmt(r.error_p95,6)}</td>
                <td>{ci(r.paired_mean_ci95_vs_one)}</td></tr>)}</tbody></table></div>
            <details className="learn-details"><summary>Inspect two-state replication and independent price diagnostics</summary>
              <p>Down: spot {fmt(tree.down_spot)} → payoff {fmt(tree.down_payoff)}. Up: spot {fmt(tree.up_spot)} → payoff {fmt(tree.up_payoff)}.</p>
              <p>Shares Δ: {fmt(tree.delta,6)}. Starting cash B: {fmt(tree.cash,6)}. Tree price: {fmt(tree.price,6)}. Risk-neutral up weight: {fmt(tree.up_risk_neutral_weight,6)}.</p>
              <p>Down, up and independent tree-price residuals: {[tree.down_residual,tree.up_residual,tree.price_residual].map(x=>fmt(x)).join(', ')}.</p>
              <p>Analytic BSM price at the realized simulation volatility: {fmt(hedge.metrics.analytic_price_at_realized_vol,6)}. Simulated discounted payoff: {fmt(hedge.metrics.terminal_payoff_pv,6)} (95% Monte Carlo interval {ci(hedge.metrics.terminal_payoff_pv_ci95)}).</p>
            </details>
            <details className="learn-details"><summary>Model limits and source</summary>
              {result.limitations.map(l=><p key={l}>{l}</p>)}
              <code className="learn-hash">dynamic_replication.py · {result.code.source_hashes['dynamic_replication.py']}</code>
              <a className="learn-link" href={evidenceBase+'/artifacts/quant_result/'+job.result!.id+'/export'}>Download replayable hedge result</a>
            </details>
          </>;
        })()}
      </section>
      <section className="learn-panel"><h2>Practice: solve both states</h2>
        <p>One-year call with spot 100 and strike 105, continuous funding rate 5%, and terminal spots 80 and 120. Write down the number of shares and the cash balance today (negative if borrowed).</p>
        <form onSubmit={e=>{e.preventDefault();check();}}>
          <div className="learn-inputs"><label>Shares Δ<input required type="number" step="any" value={delta} onChange={e=>setDelta(e.target.value)}/></label>
            <label>Starting cash B<input required type="number" step="any" value={cash} onChange={e=>setCash(e.target.value)}/></label></div>
          <div className="flex flex-wrap gap-2">
            <button className="learn-secondary" type="button" onClick={()=>{setHint(true);save({...journal,guidance:{...journal.guidance,hint:true}});}}>Show hint</button>
            <button className="learn-secondary" type="submit" disabled={!worked}>Check hedge answer</button>
            <button className="learn-secondary" type="button" disabled={!worked} onClick={()=>{setReveal(true);save({...journal,guidance:{...journal.guidance,solutionVisible:true}});}}>Reveal solution</button>
          </div>
        </form>
        {!worked&&<p className="learn-note">Run an experiment to load the independent answer receipt.</p>}
        {hint&&<p>Write the down and up cash flows as B × exp(0.05) plus Δ times terminal spot. Subtract the equations.</p>}
        {reveal&&worked&&<p>Δ = {fmt(worked.delta,6)} shares and B = {fmt(worked.cash,6)}. The shortfall on cash cancels the stock value at 80; the remaining payoff at 120 is 15.</p>}
        {attempt&&<p aria-live="polite" className="learn-feedback">{attempt.correct?'Both answers agree.':'At least one answer differs.'} Required precision: 0.0005 shares and half a cent. This checks this instance only, not mastery.</p>}
      </section>
    </div><aside>
      <section className="learn-panel"><h2>Synthetic inputs</h2>
        <form onSubmit={e=>{e.preventDefault();void start();}}><fieldset disabled={busy}>
          <label>Scenario preset<select defaultValue="" onChange={e=>{setDraft(preset(e.target.value));e.target.value='';}}>
            <option value="" disabled>Choose a preset</option>
            <option value="costed">Matched model with 10 bp costs</option><option value="frictionless">Matched, no costs</option>
            <option value="mismatch">35% realized vs 20% hedge volatility</option></select></label>
          <label>Instrument<select value={draft.option_type} onChange={e=>setDraft({...draft,option_type:e.target.value as Draft['option_type']})}>
            <option value="call">European call</option><option value="put">European put</option></select></label>
          <div className="learn-inputs">{fields.map(([key,label,min,max,,step])=>
            <label key={key}>{label}<input required type="number" value={draft[key]} min={min} max={max} step={step}
              onChange={e=>setDraft({...draft,[key]:e.target.value})}/></label>)}</div>
          <label>Prediction before you run <small>(optional)</small><textarea value={prediction}
            onChange={e=>setPrediction(e.target.value)} maxLength={2000} rows={2} placeholder="What changes as the hedge gets more frequent?"/></label>
          <button className="learn-primary" type="submit">{busy?'Running…':'Run hedge experiment'}</button>
        </fieldset></form>
        {busy&&run&&!submitting&&<button type="button" className="learn-secondary" disabled={cancelling} onClick={()=>void cancel()}>Cancel job</button>}
        {run&&!sameDraft(draft,run.draft)&&<p className="learn-note">Inputs changed. The displayed result still uses the saved inputs.</p>}
        <p aria-live="polite" className="learn-note">{submitting?'Submitting to the local engine':job.status}</p>
        {(error||job.error)&&<p className="learn-error" role="alert">{error||job.error}</p>}
      </section>
      <section className="learn-panel"><h2>Experiment journal</h2>
        <p>Predictions, notes, dated answer attempts, hints and solution visibility stay in this browser. Saved research depends on the local engine store.</p>
        {run&&result&&<>
          <p>Frozen prediction: {run.prediction||'None entered.'}</p>
          <label>Observation<textarea value={note} onChange={e=>setNote(e.target.value)} rows={2} maxLength={4000}/></label>
          <button className="learn-secondary" type="button" disabled={!note.trim()} onClick={()=>{
            save({...journal,notes:[{job:run.id,time:new Date().toISOString(),text:note.trim()},...journal.notes]});
            setNote('');
          }}>Save observation</button>
          {journal.notes.filter(n=>n.job===run.id).map((n,i)=><p key={i}>{n.text}</p>)}
        </>}
        {!!journal.runs.length&&<label>Open saved experiment<select value={run?.id||''} disabled={busy} onChange={e=>{
          const previous=journal.runs.find(r=>r.id===e.target.value);if(previous)restore(previous);
        }}><option value="">Select a run</option>
          {journal.runs.map(r=><option key={r.id} value={r.id}>{r.time.replace('T',' ').slice(0,19)} UTC · {r.id.slice(0,8)}</option>)}
        </select></label>}
        <button className="learn-secondary" type="button" disabled={!journal.runs.length&&!journal.attempts.length} onClick={exportNotebook}>Export dynamic replication notebook</button>
      </section>
    </aside></div>
    <footer><span>Synthetic research and teaching only. No market quotes, routing, or learning-mastery claim.</span></footer>
  </article>;
}
