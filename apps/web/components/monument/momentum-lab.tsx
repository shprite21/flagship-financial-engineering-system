"use client";

import { useEffect, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import type { Frame } from "@/lib/monument-tape";
import {fetchMomentum, horizons, momentumExport, type ActivityScenario, type MomentumTask,
  type MomentumView} from "@/lib/monument-momentum";

type Study=MomentumView["body"];
type Row=Study["history"][number];
const assets=["spot","future"] as const;
const colors=["var(--ce)","var(--pe)"];
const names=["Index","Futures"];
const scenarios={normal:"Baseline",surge:"8× volume · 30",late:"Late counter · 17",reset:"Counter reset · 17"};
const confirmation={positive:"Both rising",negative:"Both falling",thin:"Below normal volume",mixed:"Mixed prices",
  activity_unavailable:"Missing volume",price_unavailable:"No price score",warmup:"Needs 26 closes"};
const fmt=(v?:number|null,d=2)=>v==null?"—":v.toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d});
const pct=(v:number|null,d=2)=>v===null?"—":fmt(v*100,d)+"%";
const sign=(v:number|null,d=2,percent=false)=><span style={{color:!v?"var(--text)":v>0?"var(--ok)":"var(--down)"}}>
  {percent?pct(v,d):fmt(v,d)}</span>;
const status=(v:string|null)=>v?v.replaceAll("_"," "):"available";
const time=(stamp:string)=>stamp.slice(11,16);
const ratio=(v:number|null)=>v===null?"—":fmt(v,3)+"×";

function Scores({rows,slot,index,pick}:{rows:Row[];slot:number;index:number;pick:(n:number)=>void}){
  const start=horizons[slot]+21;
  const first=rows.length>=start?start-1:0;
  const count=rows.length-first;
  const x=(i:number)=>count===1?305:30+550*(i-first)/(count-1),y=(v:number)=>74-v*61;
  const step=Math.max(1,Math.ceil((count-1)/6));
  return <>
    <div className="mn-b-name"><strong>Momentum score</strong>
      {names.map((name,i)=><span key={name} style={{color:colors[i]}}>● {name}</span>)}
      <em>{horizons[slot]} min · from close {start}</em></div>
    <svg role="img" viewBox="0 0 600 166" aria-label="Index and futures momentum history">
      {[-1,0,1].map(v=><g key={v}><text x={19} y={y(v)+4} textAnchor="end">{v}</text>
        <path d={"M30 "+y(v)+"H580"} stroke="var(--line)" strokeDasharray={v?"4 4":undefined}/></g>)}
      {rows.map((r,i)=>i>=first&&(rows.length-i-1)%step===0?
        <text key={i} textAnchor="middle" x={x(i)} y={157}>{time(r.end)}</text>:null)}
      {rows.length<start&&<text textAnchor="middle" x={300} y={57}>Score starts after {start} closes</text>}
      {index<first?<text x={30} y={10}>Inspected minute precedes the first score</text>:
        <path d={"M"+x(index)+" 6V139"} stroke="var(--gold)" strokeDasharray="3 3"/>}
      {assets.map((asset,j)=><g key={asset} fill={colors[j]} stroke={colors[j]}>
        {rows.map((r,i)=>{
          const value=r[asset].moves[slot].score,prior=rows[i-1]?.[asset].moves[slot].score;
          if(value===null)return null;
          return <g key={i}>
            {prior!=null&&<line x1={x(i-1)} x2={x(i)} y1={y(prior)} y2={y(value)}
              strokeWidth={j?1.6:3.4} strokeDasharray={j?"5 3":undefined}/>}
            <circle cx={x(i)} cy={y(value)} r={(index===i?5:2.2)-(j?1.5:0)}/>
          </g>;
        })}
      </g>)}
      {rows.map((r,i)=>i>=first&&<rect key={i} x={x(i)-275/Math.max(1,count-1)} y={4}
        width={550/Math.max(1,count-1)} height={138}
        fill="transparent" onClick={()=>pick(i)}><title>{time(r.end)} UTC · Index {fmt(r.spot.moves[slot].score,4)} · Futures {fmt(r.future.moves[slot].score,4)}</title></rect>)}
    </svg>
    <label className="mn-v-scrub">Minute {rows[index].minute}
      <input type="range" aria-label="Momentum minute" min="1" max={rows.length} value={index+1}
        onChange={e=>pick(Number(e.target.value)-1)}/>{time(rows[index].end)} UTC</label>
  </>;
}

function Activity({r,width,select}:{r:Row;width:"one"|"five";select:(w:"one"|"five")=>void}){
  return <section>
    <div className="mn-b-name"><strong>Relative volume</strong>10 prior sessions
      <div className="mn-tabs" role="group" aria-label="Volume window">
        <button aria-pressed={width==="one"} onClick={()=>select("one")}>1 min</button>
        <button aria-pressed={width==="five"} onClick={()=>select("five")}>5 min</button></div></div>
    <table aria-label="Volume comparison"><thead><tr><th>Contract</th><th>Lots</th><th>Usual</th><th>RVOL</th>
      <th>z</th><th>Rank</th><th>Counter</th></tr></thead>
      <tbody>{r.activity.map(a=>{
        const w=a[width];
        return <tr key={a.stream}><td>{a.stream==="future"?"Futures":a.stream}</td><td>{fmt(w.lots,0)}</td>
          <td>{fmt(w.expected,1)}</td><td>{ratio(w.relative)}</td><td>{fmt(w.z)}</td><td>{pct(w.percentile,0)}</td>
          <td className={w.reason?"mn-m-gap":""}>{status(w.reason)}</td></tr>;
      })}</tbody></table>
    <div className="mn-b-name"><strong>Open interest</strong>1 min change · lots</div>
    <table><thead><tr><th>Contract</th><th>OI</th><th>Δ OI</th><th>Δ volume</th><th>Price / OI</th><th>VWAP</th></tr></thead>
      <tbody>{r.activity.map(a=><tr key={a.stream}><td>{a.stream==="future"?"Futures":a.stream}</td>
        <td>{fmt(a.oi,0)}</td><td>{fmt(a.oi_change,0)}</td><td>{fmt(a.acceleration,0)}</td>
        <td>{a.joint??"—"}</td><td>{fmt(a.vwap)}</td></tr>)}</tbody></table>
    <div className="mn-b-name"><strong>Option premiums</strong>1 min · ₹</div>
    <table aria-label="Option moves"><thead><tr><th>Leg</th><th>Close</th><th>Move</th><th>Return</th>
      <th>Prior δ</th><th>Residual</th><th>State</th></tr></thead>
      <tbody>{r.premiums.map(p=><tr key={p.side}><td>{p.side}</td><td>{fmt(p.last)}</td><td>{sign(p.change)}</td>
        <td>{sign(p.simple,3,true)}</td><td>{fmt(p.prior_delta,4)}</td><td>{fmt(p.residual,4)}</td>
        <td className={p.reason?"mn-m-gap":""}>{status(p.reason)}</td></tr>)}</tbody></table>
    <p>Residual removes the prior delta × index move. A counter gap or reset ends session VWAP.
       Price and OI changes do not identify buyers or sellers.</p>
  </section>;
}

function Detail({r,b}:{r:Row;b:Study}){
  return <><details><summary>Session levels, price statistics and option sensitivities</summary>
    <p>Fictional opening range from 05:05 to 05:20 UTC. Prior levels use assumed 11 December closes.
      Day range runs only through the inspected minute.</p>
    <table><thead><tr><th>Series</th><th>Opening gap</th><th>Since open</th><th>First 15 min</th><th>Session range</th>
      <th>S3 · S2 · S1</th><th>Pivot</th><th>R1 · R2 · R3</th></tr></thead>
      <tbody>{assets.map((asset,i)=>{
        const s=r[asset],levels=i?b.future_levels:b.spot_levels;
        return <tr key={asset}><td>{names[i]}</td><td>{sign(s.opening_gap,3,true)}</td><td>{sign(s.intraday,3,true)}</td>
          <td>{fmt(s.opening_low)} – {fmt(s.opening_high)}</td><td>{fmt(s.day_low)} – {fmt(s.day_high)}</td>
          <td>{[...levels.support].reverse().map(v=>fmt(v)).join(" · ")}</td><td>{fmt(levels.pivot)}</td>
          <td>{levels.resistance.map(v=>fmt(v)).join(" · ")}</td></tr>;
      })}</tbody></table>
    <table><thead><tr><th>Series</th><th>TR</th><th>Parkinson</th><th>Range ratio</th><th>Breakout</th>
      <th>Lag 1</th><th>Skew</th><th>Excess</th><th>Persistence</th><th>Reversals</th></tr></thead>
      <tbody>{assets.map((asset,i)=>{
        const s=r[asset];
        return <tr key={asset}><td>{names[i]}</td><td>{fmt(s.tr)}</td><td>{s.parkinson?.toExponential(4)??"—"}</td>
          <td>{ratio(s.width_ratio)}</td><td>{s.breakout??"—"}</td><td>{fmt(s.lag1,3)}</td><td>{fmt(s.skew,3)}</td>
          <td>{fmt(s.excess,3)}</td><td>{pct(s.persistence)}</td><td>{fmt(s.reversals,0)}</td></tr>;
      })}</tbody></table>
    <table><thead><tr><th>Contract</th><th>Acceleration</th><th>δ</th><th>|δ|</th><th>γ</th><th>Equivalent index points</th></tr></thead>
      <tbody>{r.premiums.map(p=><tr key={p.side}><td>{p.side==="CE"?b.model.call:b.model.put}</td>
        <td>{fmt(p.acceleration,4)}</td><td>{fmt(p.delta,5)}</td><td>{fmt(p.absolute_delta,5)}</td>
        <td>{fmt(p.gamma,7)}</td><td>{fmt(p.equivalent,3)}</td></tr>)}</tbody></table>
  </details>
  <details><summary>Calculations, assumptions and replay IDs</summary>
    <p>One fictional hour. Prices are model marks. Activity uses simulated 15-second prints and ten prior weekday samples at
      the same time, without expiry adjustment. The surge affects futures and calls in minute 30.
      Late and reset scenarios affect the futures counter in minute 17. All use the same prices.</p>
    <p>Last included receipt {r.received} · minute {r.minute} input digest {r.inputs}</p>
    <p>Engine {b.source} · replay {b.request.tape}. Keep the full simulation export for offline verification.</p>
    <table><thead><tr><th>Feature</th><th>Inputs</th><th>Window</th><th>Units</th><th>Method</th><th>Limit</th></tr></thead>
      <tbody>{b.catalogue.map(f=><tr key={f.key}><td>{f.key}</td><td>{f.inputs}</td><td>{f.lookback}</td>
        <td>{f.units}</td><td>{f.equation}</td><td>{f.missing}</td></tr>)}</tbody></table>
  </details></>;
}

export function MomentumLab({frame,restore,close}:{frame:Frame;restore:string;close:()=>void}){
  const modal=useRef<HTMLDialogElement>(null);
  const [task,request]=useState<MomentumTask>(restore?{id:restore}:{scenario:"normal"});
  const [slot,choose]=useState(1);
  const [width,select]=useState<"one"|"five">("five");
  const [index,pick]=useState(frame.minute-1);
  const [{data,problem},set]=useState<{data?:MomentumView;problem?:string}>({});
  useEffect(()=>{
    const el=modal.current!;
    el.showModal();
    return ()=>el.close();
  },[]);
  useEffect(()=>{
    let active=true;
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),30000);
    fetchMomentum(frame,task,controller.signal).then(next=>{
      if(!active)return;
      const url=new URL(window.location.href);
      url.searchParams.set("momentum",next.id);
      window.history.replaceState(window.history.state,"",url);
      set({data:next});
    }).catch(error=>{
      if(active)set({problem:error instanceof Error&&error.name==="Error"?error.message:"Momentum data unavailable or inconsistent."});
    }).finally(()=>clearTimeout(timeout));
    return ()=>{active=false;controller.abort();clearTimeout(timeout);};
  },[frame,task]);
  function run(next:MomentumTask){
    set({});
    request(next);
  }
  const b=data?.body,r=b?.history[index],bar=frame.minutes[index];
  return <dialog className="mn-log mn-breadth mn-c mn-v mn-momentum" ref={modal} aria-labelledby="mn-m-title"
    onCancel={e=>{e.stopPropagation();close();}}>
    <div className="mn-log-title">
      <h2 id="mn-m-title">Momentum &amp; activity</h2>
      <span>Synthetic · NO SIGNAL · Execution disabled</span>
      {data&&<a href={momentumExport(data.id)} download><Download size={14}/> Export momentum</a>}
      <button aria-label="Close momentum" onClick={close}><X size={17}/></button>
    </div>
    {problem?<p role="alert">{problem} <button onClick={()=>run({...task})}>Retry momentum</button>
      <button onClick={()=>run({scenario:"normal"})}>Rebuild from chart</button></p>:b&&r?<><div className="mn-c-tools">
      Price horizon
      <div className="mn-tabs" role="group" aria-label="Price horizon">
        {horizons.map((h,j)=><button key={h} aria-pressed={j===slot} onClick={()=>choose(j)}>{h} min</button>)}
      </div>
      <span>{frame.model.strike} CE / PE · {frame.model.expiry.slice(0,10)} · Frozen at {time(b.as_of)} UTC</span>
      <label>Activity scenario<select value={b.request.scenario} onChange={e=>run({scenario:e.target.value as ActivityScenario})}>
        {Object.entries(scenarios).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label>
    </div>
    <div className="mn-b-metrics mn-b-check" aria-label="Momentum summary">
      <span>Index<b>{fmt(bar.spot?.last)}</b></span><span>Futures · {frame.model.future_expiry.slice(5,10)}<b>{fmt(bar.future?.last)}</b></span>
      <span>Basis · points<b>{fmt(r.basis)}</b></span><span>1 min Δ<b>{fmt(r.basis_change,5)}</b></span>
      <span>Annual basis<b>{sign(r.annual_basis,3,true)}</b></span>
      <span>5 min futures RVOL<b>{ratio(r.activity[0].five.relative)}</b></span>
      <span>5 min agreement<b>{confirmation[r.confirmation]}</b></span>
    </div>
    <div className="mn-c-columns mn-v-panel">
      <section>
        <Scores rows={b.history} slot={slot} index={index} pick={pick}/>
        <table aria-label="Price moves"><thead><tr><th>Series</th><th>Return</th><th>Log move</th><th>Slope / min</th>
          <th>R²</th><th>Scale</th><th>Score</th></tr></thead><tbody>
          {assets.map((asset,i)=>{
            const v=r[asset].moves[slot];
            return <tr key={asset}><td style={{color:colors[i]}}>{names[i]}</td><td>{sign(v.simple,4,true)}</td><td>{sign(v.change,6)}</td>
              <td>{fmt(v.slope,6)}</td><td>{fmt(v.r2,3)}</td><td>{fmt(v.scale,6)}</td>
              <td>{v.reason?status(v.reason):fmt(v.score,4)}</td></tr>;
          })}</tbody></table>
        <table><thead><tr><th>Series</th><th>RSI 14</th><th>ATR 14</th><th>EMA 20 gap</th><th>TWAP gap</th></tr></thead>
          <tbody>{assets.map((asset,i)=><tr key={asset}><td>{names[i]}</td><td>{fmt(r[asset].rsi14)}</td>
            <td>{fmt(r[asset].atr14)}</td><td>{sign(r[asset].ema20_gap,3,true)}</td><td>{sign(r[asset].twap_gap,3,true)}</td></tr>)}</tbody></table>
        <p>Score uses 20 log changes ending before the measured move. Agreement always compares 5 min scores
          with 5 min futures volume. A dash indicates insufficient data.</p>
      </section>
      <Activity r={r} width={width} select={select}/>
    </div>
    <Detail b={b} r={r}/>
    </>:<p role="status">Verifying closed minutes…</p>}
  </dialog>;
}
