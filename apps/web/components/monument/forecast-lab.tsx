"use client";

import { useEffect, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { SignalBreakdown } from "./signal-breakdown";
import type { Frame } from "@/lib/monument-tape";
import { fetchForecast, forecastExport, modelNames, type ForecastView, type Task } from "@/lib/monument-forecast";

const fmt=(n?:number|null,digits=2)=>n==null?"—":n.toLocaleString("en-US",{
  minimumFractionDigits:digits,maximumFractionDigits:digits,
});
const percent=(n?:number|null,d=1)=>n==null?"—":fmt(n*100,d)+"%";
const time=(date:string)=>date.slice(11,16);
const shade=(value:number)=>value>0?"positive":value<0?"negative":"";
const reasons={
  warmup:"At least 21 consecutive spot closes are required.",
  missing_close:"The missing spot close interrupts the window. The next complete estimate is at minute 38.",
  zero_variance:"Estimated variance is too low to support a distribution.",
  outside_domain:"The return or projected drift is outside the supported range.",
};

function Projection({data,index,horizon}:{data:ForecastView;index:number;horizon:number}){
  const start=data.history.at(-1)?.spot;
  const actual=data.review?.subsequent??[];
  const estimates=data.current.flatMap(p=>p.estimates.length?[{minute:p.horizon,...p.estimates[index]}]:[]);
  if(!start || !estimates.length)return null;
  const marks=actual.flatMap((row,i)=>row.spot===null?[]:[{minute:i+1,price:row.spot}]);
  const prices=[start,...estimates.flatMap(m=>[m.mean_price,...m.quantiles]),...marks.map(m=>m.price)];
  const min=Math.min(...prices), max=Math.max(...prices), extent=max-min||1;
  const x=(t:number)=>76+t*10, y=(p:number)=>16+143*(max-p)/extent;
  const origin=x(0)+","+y(start);
  const lower=estimates.map(m=>x(m.minute)+","+y(m.quantiles[0]));
  const upper=estimates.map(m=>x(m.minute)+","+y(m.quantiles[2]));
  return <figure className="mn-fan">
    <figcaption><strong>NIFTY 50 · points</strong><span>Mean and 90% interval</span>
      {actual.length>0 && <span>Realized synthetic path</span>}</figcaption>
    <svg role="img" aria-label="Spot forecast with 5th and 95th percentiles" viewBox="0 0 710 190">
      {[max,(min+max)/2,min].map(p=><g key={p}>
        <line x1={76} x2={676} y1={y(p)} y2={y(p)} stroke="var(--line)" strokeDasharray="4 4"/>
        <text x={66} y={y(p)+4} textAnchor="end">{fmt(p)}</text></g>)}
      <polygon points={[origin,...lower,...upper.reverse()].join(" ")} fill="var(--ce)" opacity={.14}/>
      <polyline points={[origin,...estimates.map(m=>x(m.minute)+","+y(m.mean_price))].join(" ")}
        fill="none" strokeWidth={2} stroke="var(--ce)"/>
      {marks.length>0 && <polyline points={[origin,...marks.map(m=>x(m.minute)+","+y(m.price))].join(" ")}
        fill="none" strokeWidth={1.8} stroke="var(--pe)"/>}
      <line x1={x(horizon)} x2={x(horizon)} y1={7} y2={166} stroke="var(--gold)" strokeDasharray="3 3"/>
      {estimates.map(m=><circle key={m.minute} cx={x(m.minute)} cy={y(m.mean_price)} r={3}
        fill={m.minute===horizon?"var(--gold)":"var(--ce)"}>
        <title>{m.minute} min · {fmt(m.mean_price)} points</title></circle>)}
      {[0,5,15,30,60].map(h=><text key={h} x={x(h)} y={184} textAnchor="middle">{h?"+"+h+"m":"Issue"}</text>)}
    </svg>
  </figure>;
}

function Results({data,model,choose,slot,select}:{
  data:ForecastView;model:number;choose:(i:number)=>void;slot:number;select:(i:number)=>void;
}){
  const p=data.current[slot], estimate=p.estimates[model], review=data.review;
  const stats=review?.summary[slot*3+model];
  const matches=review?.matches.filter(m=>m.horizon===p.horizon)??[];
  const settled=matches.find(m=>m.forecast===p.id);
  return <>
    <div className="mn-fc-choice" role="group" aria-label="Forecast model">
      {modelNames.map((name,i)=><button key={name} aria-pressed={model===i} onClick={()=>choose(i)}>{name}</button>)}
      <span>{p.available}/21 consecutive marks · {data.signal}</span>
    </div>
    {!estimate || !data.current.some(row=>row.estimates.length)?
      <p role="status">{p.reason && reasons[p.reason]}</p>:
      <div className="mn-fc-area">
        <Projection data={data} index={model} horizon={p.horizon}/>
        <section aria-label="Forecast distribution" className="mn-fc-distribution">
          <h3>Next {p.horizon} min · {time(p.due)} UTC</h3>
          <div className="mn-fc-prob" aria-label="Model class probabilities">
            {["Down","Flat","Up"].map((label,i)=><div key={label}>
              <span>{label}</span><strong>{percent(estimate.probabilities[i])}</strong>
              <div><i style={{width:percent(estimate.probabilities[i],4)}}/></div>
            </div>)}
          </div>
          <div className="mn-fc-field"><span>Expected simple return</span>
            <b className={shade(estimate.mean_return)}>{percent(estimate.mean_return,3)}</b></div>
          <div className="mn-fc-field"><span>Mean absolute log return</span><b>{percent(estimate.mean_abs_log,3)}</b></div>
          <div className="mn-fc-field"><span>Median price</span><b>{fmt(estimate.quantiles[1])}</b></div>
          <div className="mn-fc-field"><span>Outcome at target</span><b>
            {settled?fmt(settled.price)+" · "+settled.direction:"Not revealed"}</b></div>
          <p>Illustrative flat band ±5 bp · Uncalibrated</p>
        </section>
      </div>}
    <div className="mn-fc-grid" role="group" aria-label="Horizon">
      {data.current.map((row,i)=>{
        const e=row.estimates[model];
        return <button key={row.id} aria-label={row.horizon+" minute horizon"} aria-pressed={i===slot} onClick={()=>select(i)}>
          <span>{row.horizon} min · {time(row.due)} UTC</span>
          <strong>{e?fmt(e.mean_price):"No estimate"}</strong>
          {e && <><span>{fmt(e.quantiles[0])} – {fmt(e.quantiles[2])}</span><span>σ {percent(e.sigma,3)}</span></>}
        </button>;
      })}
    </div>
    {stats && <section aria-label="Matured forecasts" className="mn-fc-scores">
      <h3>{p.horizon} min · {stats.scored} matched · {stats.pending} pending · {stats.unmatched} unavailable</h3>
      <table aria-label="Model comparison"><thead><tr>
        {["Model","Brier","QLIKE","Log MAE","90% coverage","Bias · last 5"].map(v=><th key={v}>{v}</th>)}
      </tr></thead><tbody>
        {review!.summary.filter(m=>m.horizon===p.horizon).map((s,i)=><tr key={s.model} data-active={i===model}>
          <td>{modelNames[i]}</td><td>{fmt(s.brier,4)}</td><td>{fmt(s.qlike,4)}</td>
          <td>{percent(s.mae_log,3)}</td><td>{percent(s.coverage)}</td><td>{percent(s.bias_last_five,3)}</td>
        </tr>)}
      </tbody></table>
      {stats.scored>0 && <details>
        <summary>Class frequencies and error history</summary>
        <p>Down / flat / up · Mean forecast {stats.forecast_share?.map(n=>percent(n)).join(" / ")} ·
          Observed {stats.actual_share?.map(n=>percent(n)).join(" / ")}</p>
        <table aria-label="Forecast errors"><thead><tr>
          {["Issued UTC","Due UTC","Close","Class","Log return","Error","Covered"].map(v=><th key={v}>{v}</th>)}
        </tr></thead><tbody>{matches.map(m=><tr key={m.forecast}>
          <td>{time(data.history[m.origin-1].end)}</td><td>{time(m.due)}</td><td>{fmt(m.price)}</td>
          <td>{m.direction}</td><td className={shade(m.actual_log)}>{percent(m.actual_log,3)}</td>
          <td>{percent(m.losses[model].error_log,3)}</td><td>{m.losses[model].covered?"Yes":"No"}</td>
        </tr>)}</tbody></table>
      </details>}
    </section>}
    <details className="mn-fc-method">
      <summary>Method and evidence</summary>
      <p>One fictional replay. Each forecast uses the last 20 one-minute spot log returns available at issue.
        Rolling uses their mean square. EWMA starts with five squared returns averaged together, then applies decay 0.94.
        Both assume zero expected simple return. Drift + EWMA projects the sample mean log return.
        Variance scales with horizon. Lines connect the four modeled horizons.</p>
      <p>Only matured forecasts with complete outcomes enter the scores. Lower Brier and QLIKE are better on the
        same observations. Error is actual minus expected log return. The windows overlap. This is a replay check,
        with no evidence of trading skill. Session, expiry, IV and regime forecasts are unavailable here.</p>
      <p>Forecast {p.id} · Inputs {p.inputs} · Book {data.book} · Engine {data.source}</p>
    </details>
  </>;
}

export function ForecastLab({frame,restore,close}:{frame:Frame;restore:string;close:()=>void}){
  const modal=useRef<HTMLDialogElement>(null);
  const [model,choose]=useState(1);
  const [slot,select]=useState(0);
  const [signals,setSignals]=useState<string|null>(()=>restore && typeof window!=="undefined"?
    new URL(window.location.href).searchParams.get("attribution"):null);
  function toggleSignals(){
    const url=new URL(window.location.href);
    url.searchParams.delete("attribution");
    window.history.replaceState(window.history.state,"",url);
    setSignals(signals===null?"":null);
  }
  const [task,request]=useState<Task>(restore?{id:restore}:{gap:false});
  const [state,setState]=useState<{data?:ForecastView;problem?:string}>({});
  const {data,problem}=state;
  useEffect(()=>{
    const el=modal.current!;
    el.showModal();
    return ()=>el.close();
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    let active=true;
    const timer=setTimeout(()=>controller.abort(),30000);
    fetchForecast(frame,task,controller.signal).then(next=>{
      if(!active)return;
      const url=new URL(window.location.href);
      url.searchParams.set("forecast",next.id);
      window.history.replaceState(window.history.state,"",url);
      setState({data:next});
    }).catch(e=>{
      if(active)setState({problem:e instanceof Error && e.name==="Error"?e.message:"Forecast unavailable or inconsistent."});
    }).finally(()=>clearTimeout(timer));
    return ()=>{active=false;controller.abort();clearTimeout(timer);};
  },[frame,task]);
  function run(next:Task){
    setState({});
    request(next);
  }
  return <dialog ref={modal} className="mn-log mn-chart mn-fc" aria-labelledby="mn-fc-title"
    onCancel={e=>{e.stopPropagation();close();}}>
    <div className="mn-log-title">
      <h2 id="mn-fc-title">Spot forecast</h2>
      <span>Synthetic NIFTY 50 · No orders</span>
      <button aria-label="Close forecast" onClick={close}><X size={17}/></button>
    </div>
    {problem?<p role="alert">{problem} <button onClick={()=>run({...task})}>Retry forecast</button>
      <button onClick={()=>run({gap:false})}>Rebuild from chart</button></p>:!data?<p role="status">Verifying forecasts…</p>:<>
      <div className="mn-fc-actions">
        <strong>Frozen at {time(data.as_of)} UTC · {fmt(data.history.at(-1)?.spot)}</strong>
        <button onClick={toggleSignals}>{signals===null?"Signal breakdown":"Back to forecast"}</button>
        {signals===null&&<label><input type="checkbox" checked={data.request.gap} onChange={e=>run({gap:e.target.checked})}/> Omit spot minute 17</label>}
        <a href={forecastExport(data.book)} download><Download size={14}/> Export forecasts</a>
        {signals===null && data.review && <a href={forecastExport(data.id)} download><Download size={14}/> Export review</a>}
      </div>
      {signals!==null?<SignalBreakdown book={data} restore={signals}/>:<>
      <div className="mn-fc-choice" role="group" aria-label="Outcome clock">
        <span>Reveal through</span>
        {[0,5,15,30,60].map(h=><button key={h} aria-pressed={data.review?.advance===h}
          onClick={()=>run({book:data.book,advance:h})}>{h?"+"+h+" min":"Issue time"}</button>)}
        {data.review?<><span>{time(data.review.through)} UTC</span>
          <button onClick={()=>run({id:data.book})}>Hide outcomes</button></>:<span>Outcomes hidden</span>}
      </div>
      <p className="mn-fc-note">{frame.minute+(data.review?.advance??0)>60?
        "Includes simulated continuation beyond the chart hour.":"Targets beyond the chart hour use a simulated continuation."}
        {" "}The replay clock stays fixed.</p>
      <Results data={data} model={model} choose={choose} slot={slot} select={select}/>
      </>}
    </>}
  </dialog>;
}
