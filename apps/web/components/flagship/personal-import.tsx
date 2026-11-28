'use client';
import {useEffect,useState} from 'react';

export const base='/integrations/engine/api/portfolio/personal';
export async function api<T>(path:string,body?:unknown):Promise<T>{
  const res=await fetch(base+path,{method:body===undefined?'GET':'POST',cache:'no-store',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await res.json() as {detail?:unknown;error?:string};
  if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:data.error||'Invalid request. Review the selected columns and values.');
  return data as T;
}
type Config={sheet:string;header:number;profile:string;mapping:Record<string,string>;options:Record<string,unknown>};
export type Batch={id:string;created:string;confirmed:string|null;config:Config};
type Meta={file:string;sheets:string[];sheet:string;header:number;columns:string[];fields:string[];profile:string;mapping:Record<string,string>;profiles:string[]};
type Receipt=Batch&{file?:string;total:number;counts:Record<string,number>;rows:{num:number;record:Record<string,string>|null;raw:string[];outcome:string;reason:string;event:string|null}[]};
export type Archive={configured:boolean;enabled:boolean;coverage:string;attempts:{id:number;session:string;state:string;detail:string}[];missed_sessions:string[];worker_error:string|null};
function bytes(file:File):Promise<string>{
  if(file.size>3500000||file.size===0)throw new Error('Choose a non-empty CSV or XLSX file up to 3.5 MB.');
  return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onerror=()=>reject(new Error('Could not read this file'));reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.readAsDataURL(file);});
}
const words=(s:string)=>s.replaceAll('_',' ');
export default function ImportDesk({batches,archive,onRefresh,through}:{batches:Batch[];archive:Archive|null;onRefresh:()=>Promise<void>;through:string}){
  const [meta,setMeta]=useState<Meta|null>(null),[receipt,setReceipt]=useState<Receipt|null>(null),[offset,setOffset]=useState(0);
  const [opts,setOpts]=useState<Record<string,unknown>>({account:'Groww'}),[override,setOverride]=useState('{}');
  const [err,setErr]=useState(''),[busy,setBusy]=useState(false),[provider,setProvider]=useState('amfi'),[symbol,setSymbol]=useState(''),[instrument,setInstrument]=useState(''),[start,setStart]=useState(''),[end,setEnd]=useState('');
  const [category,setCategory]=useState('transactions'),[find,setFind]=useState(''),[page,setPage]=useState(0),[activity,setActivity]=useState<{total:number;rows:Record<string,string>[]} |null>(null);
  useEffect(()=>{let active=true;const q=new URLSearchParams({category,instrument:find,offset:String(page*40)});if(through)q.set('through',through);
    void api<{total:number;rows:Record<string,string>[]}>('/entries?'+q).then(v=>{if(active)setActivity(v);}).catch(e=>{if(active)setErr(String(e));});
    return()=>{active=false;};},[category,find,page,through,batches]);
  const act=async(fn:()=>Promise<void>)=>{setBusy(true);setErr('');try{await fn();}catch(e){setErr(e instanceof Error?e.message:String(e));}finally{setBusy(false);}};
  function setOption(k:string,v:string){setOpts({...opts,[k]:v});setReceipt(null);}
  function change(p:Partial<Meta>){setMeta(meta?{...meta,...p}:null);setReceipt(null);}
  async function loadReceipt(id:string,from=0){
    const r=await api<Receipt>('/batches/'+id+'?offset='+from);setReceipt(r);setOffset(from);
    const m=await api<Meta>('/inspect',{file:r.file,sheet:r.config.sheet,header:r.config.header});
    setMeta({...m,profile:r.config.profile,mapping:r.config.mapping});setOpts(r.config.options);setOverride(JSON.stringify(r.config.options.overrides||{}));
  }
  async function loadFile(file:File){setReceipt(null);setMeta(null);setOverride('{}');setOpts({account:'Groww'});setOffset(0);setMeta(await api<Meta>('/upload',{data:await bytes(file)}));}
  async function selectSheet(sheet:string,header:number){if(!meta)return;setReceipt(null);setMeta(await api<Meta>('/inspect',{file:meta.file,sheet,header}));}
  async function preview(){if(!meta)return;const options={...opts,overrides:JSON.parse(override)};setReceipt(await api<Receipt>('/preview',{file:meta.file,sheet:meta.sheet,header:meta.header,profile:meta.profile,mapping:meta.mapping,options}));setOffset(0);await onRefresh();}
  return <div className="pp-stack"><section className="panel pp-panel"><h2>Statement import</h2>
    <div className="pp-controls"><label>Statement file<input type="file" accept=".xlsx,.csv,.txt" disabled={busy} onChange={e=>{const f=e.target.files?.[0];if(f)void act(()=>loadFile(f));}}/></label>
    {batches.length>0&&<label>Saved batches<select value={receipt?.id||''} disabled={busy} onChange={e=>void act(()=>loadReceipt(e.target.value))}><option value="">Choose a batch</option>{batches.map(b=><option key={b.id} value={b.id}>{words(b.config.profile)} · {String(b.config.options.date||b.created.slice(0,10))} · {b.confirmed?'confirmed':'preview'} · {b.id.slice(0,6)}</option>)}</select></label>}</div>
    {meta&&<><div className="pp-controls">
      <label>Worksheet<select value={meta.sheet} disabled={busy} onChange={e=>void act(()=>selectSheet(e.target.value,0))}>{meta.sheets.map(s=><option key={s}>{s}</option>)}</select></label>
      <label>Header row<input key={meta.sheet+meta.header} type="number" min="1" defaultValue={meta.header} onBlur={e=>{const n=Number(e.target.value);if(n!==meta.header)void act(()=>selectSheet(meta.sheet,n));}}/></label>
      <label>Source format<select value={meta.profile} onChange={e=>change({profile:e.target.value})}>{meta.profiles.map(s=><option key={s} value={s}>{words(s)}</option>)}</select></label>
      <label>Covered account<input value={String(opts.account||'Groww')} onChange={e=>setOption('account',e.target.value)}/></label>
      <label>Statement date<input type="date" value={String(opts.date||'')} onChange={e=>setOption('date',e.target.value)}/></label>
      {['groww_fund_orders','cas'].includes(meta.profile)&&<label>Payment account<select value={String(opts.funding||'')} onChange={e=>setOption('funding',e.target.value)}><option value="">Review source</option><option value="bank">External bank</option><option value="broker">Broker cash</option></select></label>}
    </div><details><summary>Column mappings and row corrections</summary><div className="pp-controls">{meta.fields.map(f=><label key={f}>{words(f)}<select value={meta.mapping[f]||''} onChange={e=>{const m={...meta.mapping};if(e.target.value)m[f]=e.target.value;else delete m[f];change({mapping:m});}}><option value="">Unmapped</option>{meta.columns.filter(Boolean).map((c,i)=><option key={i}>{c}</option>)}</select></label>)}</div><label>Overrides by source row (JSON)<textarea value={override} onChange={e=>{setOverride(e.target.value);setReceipt(null);}} placeholder={'{"12":{"instrument":"exact scheme identifier"}}'}/></label></details>
    <button className="button secondary" disabled={busy} onClick={()=>void act(preview)}>Preview rows</button></>}
    {err&&<p role="alert" className="negative">{err}</p>}
    {receipt&&<><h3>{receipt.confirmed?'Import receipt':'Batch preview'}</h3><p>{Object.entries(receipt.counts).map(([k,v])=>v+' '+k).join(' · ')} · {receipt.total} source rows</p>
    <div className="pp-scroll"><table><thead><tr>{['Row','Outcome','Source record','Review detail'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{receipt.rows.map(r=><tr key={r.num}><td>{r.num}</td><td>{r.outcome}</td><td><details><summary>{r.record?.name||r.record?.instrument||r.record?.kind||'Source cells'}</summary><p>{r.raw.join(' · ')}</p>{r.event&&<small>Event {r.event}</small>}</details></td><td>{r.reason}</td></tr>)}</tbody></table></div>
    <div className="pp-actions">{offset>0&&<button className="button secondary" onClick={()=>void act(()=>loadReceipt(receipt.id,Math.max(0,offset-60)))}>Previous rows</button>}{offset+receipt.rows.length<receipt.total&&<button className="button secondary" onClick={()=>void act(()=>loadReceipt(receipt.id,offset+60))}>Next rows</button>}{!receipt.confirmed&&<button className="button primary" disabled={busy} onClick={()=>void act(async()=>{setReceipt(await api<Receipt>('/batches/'+receipt.id+'/confirm',{}));await onRefresh();})}>Confirm batch</button>}</div></>}
  </section>
  <section className="panel pp-panel"><h2>Confirmed activity</h2><div className="pp-controls">
    <label>Record type<select value={category} onChange={e=>{setCategory(e.target.value);setPage(0);}}>{['transactions','orders','fills','statements'].map(k=><option key={k}>{k}</option>)}</select></label>
    <label>Filter activity by instrument<input type="search" value={find} onChange={e=>{setFind(e.target.value);setPage(0);}}/></label></div>
    <div className="pp-scroll"><table><thead><tr>{['Business date','Event','Instrument','Units','Amount INR','Source'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{activity?.rows.map(r=><tr key={r.id}><td>{r.date}</td><td>{words(r.kind)}</td><td>{r.name||r.instrument||'—'}</td><td>{r.quantity||'—'}</td><td>{r.amount==null?'—':Number(r.amount).toLocaleString('en-IN',{maximumFractionDigits:2})}</td><td><button className="text-button" onClick={()=>void act(()=>loadReceipt(r.batch))}>Receipt · row {r.source_row}</button></td></tr>)}</tbody></table></div>
    <div className="pp-actions"><small>{activity?.total??0} confirmed records</small>{page>0&&<button className="button secondary" onClick={()=>setPage(page-1)}>Previous records</button>}{activity&&(page+1)*40<activity.total&&<button className="button secondary" onClick={()=>setPage(page+1)}>More records</button>}</div></section>
  <section className="panel pp-panel"><h2>Historical marks</h2><div className="pp-controls">
    <label>Provider<select value={provider} onChange={e=>setProvider(e.target.value)}><option value="amfi">AMFI historical NAV</option><option value="groww">Groww historical closes</option></select></label>
    <label>{provider==='amfi'?'AMFI scheme code':'NSE symbol'}<input value={symbol} onChange={e=>setSymbol(e.target.value)}/></label>
    <label>Ledger instrument<input value={instrument} onChange={e=>setInstrument(e.target.value)}/></label>
    <label>From<input type="date" value={start} onChange={e=>setStart(e.target.value)}/></label><label>Through<input type="date" value={end} onChange={e=>setEnd(e.target.value)}/></label></div>
    <button className="button secondary" disabled={busy||!start||!end||!symbol} onClick={()=>void act(async()=>{const r=await api<Receipt>('/prices/'+provider,{symbol,instrument,start,end});await onRefresh();await loadReceipt(r.id);})}>Stage historical prices</button></section>
  {archive&&<section className="panel pp-panel"><h2>Groww read-only archive</h2><p>{archive.configured?'Local token configured':'File imports available · Groww token absent'}</p><div className="pp-actions">
    <button className="button secondary" disabled={busy||!archive.configured} onClick={()=>void act(async()=>{await api('/archive/sync',{});await onRefresh();})}>Sync current session</button>
    <label><input type="checkbox" checked={archive.enabled} disabled={busy||(!archive.configured&&!archive.enabled)} onChange={e=>void act(async()=>{await api('/archive/configure',{enabled:e.target.checked});await onRefresh();})}/> Archive daily after close</label></div>
    {archive.worker_error&&<p>{archive.worker_error}</p>}{archive.missed_sessions?.length>0&&<p>Report backfill required for {archive.missed_sessions.join(', ')}</p>}
    {archive.attempts.map(a=><p key={a.id}>{a.session} · {a.state} · {a.detail} {a.state==='complete'&&<button className="button secondary" onClick={()=>void act(async()=>{const r=await api<Receipt>('/archive/'+a.id+'/preview',{});await onRefresh();await loadReceipt(r.id);})}>Review archive</button>}</p>)}</section>}
  </div>;
}
