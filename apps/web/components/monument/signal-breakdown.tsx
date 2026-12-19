"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Download } from "lucide-react";
import { attributionExport, defaults, fetchAttribution, names,
  type Attribution, type Settings } from "@/lib/monument-attribution";
import type { ForecastView } from "@/lib/monument-forecast";

const fmt=(x:number|null,d=3)=>x===null?"—":(x>0?"+":"")+x.toFixed(d);
const pct=(x:number|null)=>x===null?"—":(x*100).toFixed(1)+"%";
const color=(x:number|null)=>x===null||x===0?"":x>0?"positive":"negative";
const reasons={warmup:"Need 26 consecutive closes",missing_close:"Missing spot close in the window",
  outside_domain:"Move outside the supported range",zero_variance:"Prior variance too small"};

function Momentum({data}:{data:Attribution["body"]}){
  const row=data.history.at(-1)!;
  return <section aria-label="Replay momentum" className="mn-mom">
    <h3>Five-minute momentum <span>· Replay</span></h3>
    <div className="mn-mom-figure">
      <div><strong>{fmt(row.momentum)}</strong><small>{row.reason?reasons[row.reason]:row.available+" closes · "+row.end.slice(11,16)+" UTC"}</small></div>
      <svg viewBox="0 0 360 86" role="img" aria-label="Spot momentum through issue time on a scale from negative one to one">
        <path d="M0 43H360" stroke="var(--muted)" strokeDasharray="3 3"/>
        {data.history.map((r,i)=>{
          const w=360/data.history.length;
          return r.momentum!==null&&<rect key={r.end} x={i*w+1} width={w-2} y={43-40*Math.max(r.momentum,0)}
            height={40*Math.abs(r.momentum)} fill={r.momentum>=0?"#58bcf6":"#b397fe"}>
            <title>{r.end.slice(11,16)+" UTC · "+fmt(r.momentum)}</title></rect>;
        })}
      </svg>
    </div>
    <div className="mn-mom-values">
      <span>Simple return <b className={color(row.simple)}>{row.simple===null?"—":fmt(row.simple*100)+"%"}</b></span>
      <span>Log return <b className={color(row.change)}>{row.change===null?"—":fmt(row.change*100)+"%"}</b></span>
      <span>Slope / min <b>{row.slope===null?"—":fmt(row.slope*100,4)+"%"}</b></span>
      <span>Prior scale <b>{row.scale===null?"—":(row.scale*100).toFixed(3)+"%"}</b></span>
    </div>
    <p>Blank minutes have no score. The scale uses 20 returns ending before the measured move.</p>
  </section>;
}

function Example({saved,run}:{saved:Attribution;run:(t:Settings)=>void}){
  const {body:data}=saved;
  const demo=data.illustrative;
  const [dirty,edit]=useState(false);
  const [warning,warn]=useState("");
  function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    const weights=names.map((_,i)=>Number(form.get("w"+i)));
    const example=names.map((_,i)=>form.get("v"+i)===""?null:Number(form.get("v"+i)));
    if(!weights.some(w=>w>0)){warn("At least one weight must be positive.");return;}
    run({weights,example});
  }
  return <form className="mn-weights" onSubmit={submit} onChange={()=>{edit(true);warn("");}}>
    <div className="mn-fc-actions">
      <strong>Manual example · Hypothetical inputs</strong>
      <span>Separate from replay and forecasts</span>
      <button type="button" onClick={()=>run(defaults)}>Reset example</button>
      <button type="submit">Apply weights</button>
    </div>
    <table aria-label="Illustrative contributions"><thead><tr>
      <th>Component</th><th>Value (−100 to 100)</th><th>Weight (0 to 100)</th><th>Normalized</th>
      <th>Contribution</th><th>Negative ← 0 → positive</th>
    </tr></thead><tbody>{demo.terms.map((t,i)=><tr key={t.name}>
      <td>{t.name}</td>
      <td><input type="number" min={-100} max={100} step={1} name={"v"+i} aria-label={t.name+" value"}
        defaultValue={data.request.example[i]??""} placeholder="Missing"/></td>
      <td><input type="number" min={0} max={100} step={1} name={"w"+i} aria-label={t.name+" weight"}
        required defaultValue={data.request.weights[i]}/></td>
      <td>{dirty?"—":pct(t.weight)}</td>
      <td>{dirty?"—":t.missing?"Missing":fmt(t.contribution,4)}</td>
      <td><div className="mn-term-bar">{!dirty && t.contribution!==null && <i style={{
        left:(50+50*Math.min(0,t.contribution))+"%",width:50*Math.abs(t.contribution)+"%",
        background:t.contribution>=0?"#58bcf6":"#b397fe"}}/>}</div></td>
    </tr>)}</tbody></table>
    {warning?<p role="alert">{warning}</p>:dirty?<p role="status">Unapplied edits. Apply weights to save a new example.</p>:
      <div className="mn-mom-values" role="status">
        <span>Example score <b>{fmt(demo.score)}</b></span>
        <span>Weight covered <b>{pct(demo.coverage)}</b></span>
        <span>Agreement <b>{pct(demo.agreement)}</b></span>
        <span>Adjusted <b>{fmt(demo.adjusted)} · {demo.band}</b></span>
        <a href={attributionExport(saved.id)} download><Download size={14}/> Export breakdown</a>
      </div>}
    <p>Values are hundredths. Leave any value blank to suppress the total, even with zero weight. All five inputs are required.</p>
  </form>;
}

export function SignalBreakdown({book,restore}:{book:ForecastView;restore:string}){
  const [task,setTask]=useState<{target:string|Settings}>({target:restore||defaults});
  const [state,setState]=useState<{saved?:Attribution;error?:string}>({});
  const {saved,error}=state;
  const data=saved?.body;
  function run(target:string|Settings){setState({});setTask({target});}
  useEffect(()=>{
    const controller=new AbortController();
    let active=true;
    const timer=setTimeout(()=>controller.abort(),30000);
    fetchAttribution(book,task.target,controller.signal).then(next=>{
      if(!active)return;
      const url=new URL(window.location.href);
      url.searchParams.set("attribution",next.id);
      window.history.replaceState(window.history.state,"",url);
      setState({saved:next});
    }).catch(e=>{
      if(active)setState({error:e instanceof Error && e.name==="Error"?e.message:"Inconsistent or unavailable signal inputs."});
    }).finally(()=>clearTimeout(timer));
    return ()=>{active=false;controller.abort();clearTimeout(timer);};
  },[book,task]);
  if(error)return <p role="alert">{error} <button onClick={()=>run(task.target)}>Retry breakdown</button>
    <button onClick={()=>run(defaults)}>Use defaults</button></p>;
  if(!saved||!data)return <p role="status">Checking frozen inputs…</p>;
  return <>
    <div className="mn-signal">
      <Momentum data={data}/>
      <section>
        <h3>Replay composite · <span>NO SIGNAL</span></h3>
        <table aria-label="Frozen replay inputs"><tbody>{data.replay.terms.map(t=><tr key={t.name}>
          <td>{t.name}</td><td>{t.missing??fmt(t.value)}</td>
        </tr>)}</tbody></table>
        <p>Missing inputs block the replay score. The manual example cannot supply them.</p>
      </section>
    </div>
    <Example saved={saved} run={run}/>
    <details><summary>Signal methods and minute history</summary>
      <p>Weighted score = sum of each input × normalized weight. Agreement = absolute score divided by the sum
        of absolute contributions, or zero if all contributions are zero. Adjusted score = score × agreement.
        The positive and negative bands begin at ±0.20 inclusive. Agreement measures how much the contributions cancel.</p>
      {data.catalogue.map(x=><p key={x.name}>{x.name} = {x.equation} · {x.units} · {x.closes} closes</p>)}
      <table aria-label="Momentum history"><thead><tr><th>UTC</th><th>Price</th><th>Prior end</th>
        <th>Scale</th><th>Momentum</th></tr></thead><tbody>{data.history.map((r,i)=><tr key={r.end}>
          <td>{r.end.slice(11,16)}</td><td>{book.history[i].spot?.toFixed(2)??"—"}</td>
          <td>{r.prior_end?.slice(11,16)??"—"}</td><td>{r.scale?.toFixed(7)??"—"}</td>
          <td>{r.reason?reasons[r.reason]:fmt(r.momentum)}</td></tr>)}</tbody></table>
      <p>Source {data.source} · Save Export forecasts alongside the breakdown for offline replay.</p>
    </details>
  </>;
}
