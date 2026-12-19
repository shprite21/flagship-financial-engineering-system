'use client';
import {useEffect, useState} from 'react';
import {BookOpen, CheckCheck, FlaskConical, NotebookPen, Play, ScanLine, SlidersHorizontal} from 'lucide-react';
import {useEvidenceJob} from '@/lib/flagship/use-evidence-job';
import {PricingMethods} from './pricing-methods';
import {McPricingBenchmark} from './mc-pricing-benchmark';
import {CurveLesson} from './curve-lesson';
import {DynamicReplicationLab} from './dynamic-replication-lab';
import {HmmForecastLesson} from './hmm-forecast-lesson';
import forecastReference from '@/lib/flagship/hmm-forecast-reference.json';
import reference from '@/lib/flagship/replication-reference.json';
import {evidenceApi, evidenceBase} from '@/lib/flagship/evidence-api';
import {displayNumber as fmt, readJournal, saveEntry, type Experiment, type Entry, type JournalRun, type Terms} from '@/lib/flagship/learning-records';
import {prediction} from '@/lib/flagship/replication-curriculum';
import {Practice, Theory} from './learning-theory';
import {ReplicationPlot} from './replication-plot';
import {ExperimentComparison} from './experiment-comparison';
import './learning-lab.css';

const views=[['Experiment',FlaskConical],['Theory',BookOpen],['Practice',CheckCheck],['Notebook',NotebookPen]] as const;
type View=typeof views[number][0];
const fields:{key:keyof Terms;label:string;min:number;max:number;scale:number}[]=[
  {key:'spot',label:'Spot price',min:.01,max:1e6,scale:1},
  {key:'strike',label:'Strike price',min:.01,max:1e6,scale:1},
  {key:'maturity_years',label:'Time to expiry · years',min:0,max:10,scale:1},
  {key:'rate',label:'Funding rate · %',min:-20,max:100,scale:100},
  {key:'volatility',label:'Volatility · %',min:0,max:300,scale:100}
];
const draftFrom=(terms:Terms)=>Object.fromEntries(fields.map(f=>[f.key,String(terms[f.key]*f.scale)]));
const artifactUrl=(id:string)=>evidenceBase+'/artifacts/quant_result/'+encodeURIComponent(id)+'/export';
function errorText(e:unknown){return e instanceof Error?e.message:'The request failed. Try again.';}

export default function LearningLab({navigate}:{navigate:(page:string)=>void}) {
  const [lesson,setLesson]=useState<'parity'|'curve'|'hmm'|'dynamic'>('parity');
  const [view,setView]=useState<View>('Experiment'),[concept,setConcept]=useState('put-call-parity');
  const [draft,setDraft]=useState(()=>draftFrom(reference.configuration)),[hypothesis,setHypothesis]=useState('');
  const [study,setStudy]=useState<Experiment>(reference),[artifact,setArtifact]=useState('');
  const [entries,setEntries]=useState<Entry[]>([]),[selected,setSelected]=useState<JournalRun|null>(null);
  const [loadedRun,setLoadedRun]=useState<JournalRun|null>(null),[refresh,setRefresh]=useState(0);
  const [status,setStatus]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[storageError,setStorageError]=useState('');
  const [reflection,setReflection]=useState('');
  useEffect(()=>{
    const read=()=>{try {setEntries(readJournal(localStorage));} catch {setStorageError('Browser storage is unavailable. This session can still display your work.');}};
    read();window.addEventListener('storage',read);return()=>window.removeEventListener('storage',read);
  },[]);
  function record(e:Entry) {
    setEntries(old=>[e,...old.filter(x=>x.id!==e.id)]);
    try {saveEntry(localStorage,e);} catch {setStorageError('This browser could not retain the entry. Export your notebook before leaving.');}
  }
  const job=useEvidenceJob<Experiment>(selected?.id,'replication-lab',refresh);
  useEffect(()=>{
    if(!selected)return;
    if(job.error){setError(job.error);setStatus('');setBusy(false);return;}
    if(job.status)setStatus(job.status);
    if(job.result){
      setArtifact(job.result.id);setStudy(job.result.artifact);setLoadedRun(selected);
      setReflection('');setBusy(false);
    }
  },[selected,job.error,job.status,job.result]);
  function load(run:JournalRun) {
    setDraft(draftFrom(run.terms));setHypothesis(run.prediction);setError('');setStatus('Opening saved job');setBusy(true);
    setSelected(run);setRefresh(v=>v+1);setView('Experiment');
  }
  async function run() {
    setError('');setBusy(true);setStatus('Submitting to the local engine');
    try {
      const terms={...reference.configuration};
      for(const f of fields){
        const v=Number(draft[f.key]);
        if(!draft[f.key]?.trim()||!Number.isFinite(v)||v<f.min||v>f.max) throw new Error('Check '+f.label+'.');
        terms[f.key]=v/f.scale;
      }
      const job=await evidenceApi<{id:string;kind:string}>('/actions/replication-lab',terms);
      if(job.kind!=='job'||!job.id) throw new Error('No research job was returned.');
      const item:JournalRun={kind:'run',id:job.id,time:new Date().toISOString(),prediction:hypothesis.trim(),terms};
      record(item);setSelected(item);setRefresh(v=>v+1);
    } catch(e){setError(errorText(e));setStatus('');setBusy(false);}
  }
  const m=study.results.Replication.metrics, t=study.configuration;
  const dirty=fields.some(f=>draft[f.key]===''||Math.abs(Number(draft[f.key])-t[f.key]*f.scale)>1e-12);
  const runs=entries.filter((e):e is JournalRun=>e.kind==='run');
  const hashes=study.code?.source_hashes||study.source_hashes||{};
  function exportNotebook(){
    const url=URL.createObjectURL(new Blob([JSON.stringify({schema:'parity-notebook.v1',entries},null,2)],{type:'application/json'}));
    const a=document.createElement('a');a.href=url;a.download='replication-notebook.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  if(lesson==='dynamic')return <DynamicReplicationLab back={()=>setLesson('parity')}/>;
  if(lesson==='curve')return <CurveLesson back={()=>setLesson('parity')} entries={entries} record={record} storageError={storageError}/>;
  if(lesson==='hmm')return <article className="learning-lab">
    <button className="learn-link" onClick={()=>setLesson('parity')}>Return to put–call parity</button>
    <header className="learn-head"><div><h1>Hidden Markov forecasts</h1>
      <p>Use a filtered state distribution to predict tomorrow's state, then score a prediction about a return you can observe.</p></div></header>
    <section className="learn-panel"><h2>The six-equity reference study</h2>
      <p>Four forecast origins span three fits to {forecastReference.assets.join(', ')}. These stocks were selected retrospectively.
        The historical study scored {forecastReference.metrics.scored_observations.toLocaleString()} sessions from {forecastReference.start} to {forecastReference.end}.</p>
      <p>Mean Brier loss was {fmt(forecastReference.metrics.hmm_brier,6)} for the HMM and {fmt(forecastReference.metrics.baseline_brier,6)} for the training-frequency baseline.
        The paired 95% interval for baseline loss minus model loss was [{forecastReference.paired_interval.map(v=>fmt(v,6)).join(', ')}]. It includes zero.</p>
    </section>
    <div className="learn-panel"><HmmForecastLesson id={forecastReference.id} fits={forecastReference.fits}
      origins={forecastReference.origins} scores={forecastReference.scores}/></div>
    <details className="learn-panel"><summary>Historical source and selection</summary>
      <p>Adjusted prices were captured {forecastReference.captured_utc}. The examples are the first forecast, the last before the first refit, and the first forecasts of the next two fits.</p>
      <p className="break-all">Study summary SHA-256 {forecastReference.summary_sha256}</p>
      <p className="break-all">Price panel SHA-256 {forecastReference.panel_sha256}</p></details>
  </article>;
  return <article className="learning-lab">
    <nav className="flex flex-wrap gap-4" aria-label="Other learning topics">
      <button className="learn-link" onClick={()=>setLesson('dynamic')}>Study dynamic replication</button>
      <button className="learn-link" onClick={()=>setLesson('curve')}>Study bond bootstrapping</button>
      <button className="learn-link" onClick={()=>setLesson('hmm')}>Study hidden Markov forecasts</button></nav>
    <header className="learn-head"><div><div className="learn-kicker"><span/>Learning lab <b>/</b> Derivatives</div>
      <h1>Put–call parity</h1><p>Can a call and a bond replicate the value of an insured share?</p></div>
      <div className="learn-identity" aria-label="Put-call parity equation">C + Ke<sup>−rτ</sup> <em>=</em> S + P</div></header>
    <nav className="learn-views" aria-label="Learning lab sections">{views.map(([v,Icon])=><button key={v} aria-pressed={v===view} onClick={()=>setView(v)}><Icon size={16}/>{v}</button>)}</nav>
    {storageError&&<p className="learn-error" role="alert">{storageError}</p>}
    {view==='Experiment'&&<>
      <div className="learn-result-head"><strong>{artifact?'Saved experiment':'Reference experiment'}</strong><span>European options · Theoretical values per share</span></div>
      <div className="learn-metrics">{[['Call + discounted strike',m.call_bond,'Call '+fmt(m.call)+' + bond '+fmt(m.discounted_strike)],['Share + put',m.put_share,'Spot '+fmt(t.spot)+' + put '+fmt(m.put)],['Parity residual',m.residual,m.parity_pass?'Within tolerance':'Outside tolerance']].map(([label,value,detail])=><div key={String(label)}><small>{label}</small><strong>{fmt(Number(value),5)}</strong><span>{detail}</span></div>)}</div>
      <div className="learn-grid"><div><ReplicationPlot study={study}/>
        <section className="learn-panel"><div className="learn-kicker"><ScanLine size={15}/>Numerical checks</div><h2>Replication diagnostics</h2>
          <div className="learn-grid-scroll"><table><thead><tr><th>Measure</th><th>Result</th><th>Interpretation</th></tr></thead><tbody>
            <tr><th>Price residual</th><td>{fmt(m.residual)}</td><td>Absolute tolerance {fmt(m.tolerance)}</td></tr>
            <tr><th>Δ call − Δ put − 1</th><td>{fmt(m.delta_residual)}</td><td>Zero where both derivatives exist</td></tr>
            <tr><th>Call delta</th><td>{fmt(m.call_delta,6)}</td><td>Analytical derivative</td></tr>
            <tr><th>Finite-difference delta</th><td>{fmt(m.fd_call_delta,6)}</td><td>Centered spot bump ±{fmt(m.fd_bump,6)}</td></tr>
            <tr><th>Delta approximation error</th><td>{fmt(m.fd_error,6)}</td><td>Finite difference minus analytical</td></tr>
          </tbody></table></div>
          <details className="learn-details"><summary>Inspect implementation and provenance</summary>
            <p>Each leg uses <code>options.values</code>. The engine prices both legs separately, adds the financing or stock position and checks the difference. The expiry table uses the contract payoffs directly.</p>
            {['options.py','replication.py'].map(name=><div key={name}><b>{name}</b><code className="learn-hash">{hashes[name]}</code>
              {study.source_files?.[name]&&<details><summary>Read {name}</summary><pre>{study.source_files[name]}</pre></details>}</div>)}
            {study.limitations.map(l=><p key={l}>{l}</p>)}
            {artifact?<a className="learn-link" href={artifactUrl(artifact)}>Download replayable result</a>:<p>Run the reference configuration to save the complete engine source and replay artifact.</p>}
          </details></section></div>
        <aside><section className="learn-panel"><div className="learn-kicker"><SlidersHorizontal size={15}/>Model inputs</div><h2>Contract terms</h2>
          <form onSubmit={e=>{e.preventDefault();void run();}}><fieldset disabled={busy}>
          <label>Scenario preset<select defaultValue="" onChange={e=>{const key=e.target.value;if(!key)return;const next={...reference.configuration};if(key==='vol')next.volatility=.4;if(key==='expiry')next.maturity_years=0;if(key==='negative')next.rate=-.02;setDraft(draftFrom(next));e.target.value='';}}>
            <option value="" disabled>Choose a scenario</option><option value="reference">Reference terms</option><option value="vol">Double volatility</option><option value="expiry">At expiry</option><option value="negative">Negative funding rate</option></select></label>
          <div className="learn-inputs">{fields.map(f=><label key={f.key}>{f.label}<input type="number" step="any" required min={f.min} max={f.max} value={draft[f.key]} onChange={e=>setDraft({...draft,[f.key]:e.target.value})}/></label>)}</div>
          <input className="learn-vol-slider" type="range" aria-label="Adjust volatility in percent" min="0" max="300" step="0.5"
            value={Number(draft.volatility)||0} onChange={e=>setDraft({...draft,volatility:e.target.value})}/>
          <label>Your prediction <small>(optional)</small><textarea maxLength={2000} rows={2} placeholder="What will change in the spread?" value={hypothesis} onChange={e=>setHypothesis(e.target.value)}/></label>
          <button className="learn-primary" type="submit" disabled={busy}><Play size={15}/>{busy?'Working…':'Run experiment'}</button></fieldset></form>
          {dirty&&<p className="learn-note">Inputs changed. The chart still shows the displayed experiment.</p>}
          <p aria-live="polite" className="learn-note">{status}</p>{error&&<p role="alert" className="learn-error">{error}</p>}
          </section><section className="learn-panel"><h3>Try a volatility shock</h3><p>{prediction}</p><button className="learn-link" onClick={()=>setView('Theory')}>Explore the proof</button></section></aside>
      </div>
      <PricingMethods terms={study.configuration}/>
      <McPricingBenchmark terms={study.configuration}/>
      {loadedRun&&<ExperimentComparison study={study} run={loadedRun} artifactId={artifact}
        notes={entries.filter(e=>e.kind==='reflection').filter(e=>e.job===loadedRun.id)}/>}
      {loadedRun&&<section className="learn-panel"><h2>Experiment notes</h2><p>{loadedRun.prediction||'No prediction was entered for this run.'}</p>
        <label>Interpret this result<textarea rows={2} maxLength={4000} value={reflection} onChange={e=>setReflection(e.target.value)}/></label><button className="learn-secondary" disabled={!reflection.trim()} onClick={()=>{record({kind:'reflection',id:crypto.randomUUID(),time:new Date().toISOString(),job:loadedRun.id,text:reflection.trim()});setReflection('');setView('Notebook');}}>Save observation</button></section>}
    </>}
    {view==='Theory'&&<Theory initialConcept={concept}/>}
    {view==='Practice'&&<Practice entries={entries} record={record} review={id=>{setConcept(id);setView('Theory');}}/>}
    {view==='Notebook'&&<section className="learn-panel"><div className="learn-panel-head"><div><div className="learn-kicker">Research record</div><h2>Experiment notebook</h2></div><button className="learn-secondary" disabled={!entries.length} onClick={exportNotebook}>Export notebook</button></div>
      <p>Predictions, observations and assessment attempts stay in this browser. The local engine stores frozen computations.</p>
      {!runs.length&&<p>Run an experiment to start a notebook entry.</p>}{runs.map(r=><details key={r.id} className="learn-details"><summary>{r.time.replace('T',' ').slice(0,19)} UTC · Spot {fmt(r.terms.spot)} · σ {fmt(r.terms.volatility*100)}%</summary>
        <p>{r.prediction||'No prediction entered.'}</p>{entries.map(e=>e.kind==='reflection'&&e.job===r.id?<p key={e.id}>{e.text}</p>:null)}
        <button disabled={busy} className="learn-secondary" onClick={()=>load(r)}>Open saved job</button></details>)}
      <button className="learn-link" onClick={()=>setView('Practice')}>View assessment history</button></section>}
    <footer><span>Related workbench</span><button className="learn-link" onClick={()=>navigate('Derivatives pricing and market making')}>Derivatives pricing and market making</button></footer>
  </article>;
}

