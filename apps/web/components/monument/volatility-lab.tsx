"use client";

import { useEffect, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { loadStudy, surfaceExport, type Study, type SurfaceReport } from "@/lib/monument-surface";
import type { Leg, Snapshot } from "@/lib/monument";

const num=(n:number,d=2)=>n.toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d});
const pct=(n:number|null)=>n===null?"—":num(n*100)+"%";
const points=(n:number|null)=>n===null?"—":num(n*100,3)+" pp";
const date=(s:string)=>new Date(s).toLocaleDateString("en-GB",{day:"2-digit",month:"short",timeZone:"UTC"});
const price=(p:number)=>"₹"+num(p);
const curve=["var(--ce)","var(--pe)","var(--gold)"];

function Stat({label,children}:{label:string;children:React.ReactNode}){
  return <div><span>{label}</span><strong>{children}</strong></div>;
}

function Smile({report,tenor,cycle,leg,pick}:{
  report:SurfaceReport;tenor:number;cycle:number;leg:number;pick:(i:number)=>void;
}){
  const ref=useRef<SVGSVGElement>(null);
  const [errors,toggle]=useState(false);
  const [width,resize]=useState(620);
  useEffect(()=>{
    const observer=new ResizeObserver(([{contentRect}])=>resize(Math.max(230,Math.round(contentRect.width))));
    if(ref.current)observer.observe(ref.current);
    return ()=>observer.disconnect();
  },[]);
  const {grid,slices,fits}=report;
  const values=[...slices.flatMap(sl=>sl.iv.filter((v):v is number=>v!==null)),
    ...fits.flatMap(f=>f.nodes.map(n=>n.mid_iv))];
  const low=Math.floor(Math.min(...values)*100), high=Math.ceil(Math.max(...values)*100);
  const nodes=fits[cycle].nodes;
  const side=nodes[leg].side;
  const active=nodes[leg];
  const book=nodes.filter(n=>n.side===side);
  const bound=Math.ceil(4*Math.max(...book.flatMap(n=>[Math.abs(n.residual),n.ask-n.mid,n.mid-n.bid])))/4;
  const upper=errors?bound:high/100, lower=errors?-bound:low/100;
  const x=(k:number)=>46+(k+.025)/.05*(width-62);
  const y=(v:number)=>15+(upper-v)/(upper-lower || 1)*180;
  const mark=(n:typeof active)=>errors?n.residual:n.mid_iv;
  const lines=tenor===0||tenor===8?[0,8]:[0,8,tenor];
  return <figure className="mn-smile">
    <figcaption>
      <div role="group" aria-label="Study plot">
        <button aria-pressed={!errors} onClick={()=>toggle(false)}>Implied volatility</button>
        <button aria-pressed={errors} onClick={()=>toggle(true)}>Price errors</button>
      </div>
      {errors?<><span style={{color:curve[cycle]}}>{date(fits[cycle].expiry)} {side} · Model − mid</span>
        <span>Shaded bars · Bid to ask</span></>:
        lines.map((idx,i)=><span key={idx} style={{color:curve[i]}}>{date(slices[idx].expiry)}{i===2?" · model":""}</span>)}
    </figcaption>
    <svg width="100%" height="228" viewBox={"0 0 "+width+" 228"} ref={ref} role="img"
      aria-label={errors?"Price errors relative to mid and bid-ask spreads":"Weekly and monthly fitted volatility versus log-forward moneyness"}
      onPointerDown={event=>{
        const bounds=event.currentTarget.getBoundingClientRect();
        const target=(event.clientX-bounds.left)*width/bounds.width;
        const delta=(i:number)=>Math.abs(x(nodes[i].k)-target);
        pick(nodes.reduce((best,node,i)=>node.side===side && delta(i)<delta(best)?i:best,leg));
      }}>
      {[0,1,2,3,4].map(i=>{
        const level=lower+i*(upper-lower)/4;
        return <g key={i}>
          <line x1={46} x2={width-16} y1={y(level)} y2={y(level)}
            stroke={errors && i===2?"var(--muted)":"var(--line)"} strokeDasharray="3 4"/>
          <text y={y(level)+4} x={40} textAnchor="end">{errors?price(level):num(level*100,1)+"%"}</text>
        </g>;
      })}
      {[-2,-1,0,1,2].map(k=><text key={k} x={x(k/100)} y={218} textAnchor="middle">{k}%</text>)}
      <line x1={x(0)} x2={x(0)} y1={8} y2={200} stroke="var(--muted)" strokeDasharray="3 5"/>
      {errors?book.map(n=><rect key={n.contract} x={x(n.k)-5} y={y(n.ask-n.mid)}
        width="10" height={y(n.bid-n.mid)-y(n.ask-n.mid)} fill={curve[cycle]} opacity=".22"/>):
        lines.map((idx,i)=><polyline key={idx}
        points={slices[idx].iv.flatMap((v,j)=>v===null?[]:[x(grid[j])+","+y(v)]).join(" ")}
        stroke={curve[i]} strokeWidth={i===2?2.2:1.8} strokeDasharray={i===2?"5 3":undefined} fill="none"/>)}
      <line x1={x(active.k)} x2={x(active.k)} y1={8} y2={200} stroke="var(--gold)" opacity=".65"/>
      {nodes.map((n,i)=>n.side===side && <g key={n.contract} transform={"translate("+x(n.k)+" "+y(mark(n))+")"}>
        <title>{n.contract+" · "+(errors?price(n.residual):pct(n.mid_iv))+(n.holdout?" · Held out":" · Training")}</title>
        {i===leg && <circle r={7} fill="var(--panel)" stroke="var(--gold)" strokeWidth={1.6}/>}
        {n.holdout?<path d="M0 -4 L4 0 0 4 -4 0 Z" fill="var(--panel)" stroke={curve[cycle]} strokeWidth={1.6}/>:
          <circle r={2.7} fill={curve[cycle]} stroke="var(--panel)" strokeWidth={.6}/>}
      </g>)}
    </svg>
    <div className="mn-smile-key"><span>ln(K/F) · 0% at forward</span>
      <span>{date(fits[cycle].expiry)} {side} · ● Training · ◇ Held out</span></div>
  </figure>;
}

function StudyView({study,initialIndex,initialCycle}:{
  study:Study;initialIndex:number;initialCycle:number;
}){
  const r=study.report;
  const [tenor,setTenor]=useState(initialCycle*8);
  const [cycle,setCycle]=useState(initialCycle);
  const [leg,pick]=useState(initialIndex);
  const sl=r.slices[tenor], f=r.fits[cycle], n=f.nodes[leg];
  const misses=f.nodes.filter(q=>q.fitted_price<q.bid || q.fitted_price>q.ask).length;
  const inside=n.fitted_price>=n.bid && n.fitted_price<=n.ask;
  return <>
    <div className="mn-vol-asof">
      <strong>NIFTY 50 · {num(r.spot)}</strong>
      <span>{r.cutoff.slice(0,10)} · {r.cutoff.slice(11,19)} UTC</span>
      <a href={surfaceExport(study.id)} download><Download size={14}/> Export study</a>
    </div>
    {r.flags.length>0 && <p role="alert">Review violations · {r.flags.join(", ")}</p>}
    <div className="mn-vol-stats">
      <Stat label={tenor===0||tenor===8?"Fitted tenor":"Interpolated tenor"}>{date(sl.expiry)} · {num(sl.years*365)} days</Stat>
      <Stat label="ATM forward IV">{pct(sl.atm)}</Stat>
      <Stat label="Move proxy">±{num(sl.move_points)} pts</Stat>
      <Stat label="25Δ risk reversal">{points(sl.reversal)}</Stat>
      <Stat label="25Δ butterfly">{points(sl.butterfly)}</Stat>
    </div>
    {sl.reversal===null && <p className="mn-wings">25Δ {sl.call25===null && sl.put25===null?"call and put":sl.call25===null?"call":"put"} outside strike coverage. No extrapolation.</p>}
    <div className="mn-vol-main">
      <Smile report={r} tenor={tenor} cycle={cycle} leg={leg} pick={pick}/>
      <section className="mn-tenors" aria-label="ATM term structure">
        <h3>ATM term structure</h3>
        <div className="mn-tenor"><span>Days</span><span>Forward</span><span>ATM IV</span></div>
        {r.slices.map((s,i)=><button key={s.expiry} aria-pressed={i===tenor} onClick={()=>{
          setTenor(i);
          if(i===0 || i===8)setCycle(i/8);
        }}
          aria-label={"Inspect "+num(s.years*365)+" days"} className="mn-tenor">
          <span>{num(s.years*365)}{i===0||i===8?" •":""}</span>
          <span>{num(s.forward)}</span><strong>{pct(s.atm)}</strong>
        </button>)}
      </section>
    </div>
    <div className="mn-vol-inspect">
      <h3>Quote inspector</h3>
      <select aria-label="Quote expiry" value={cycle} onChange={e=>{
        const index=Number(e.target.value);
        setCycle(index);
        setTenor(index*8);
      }}>
        {r.fits.map((fit,i)=><option key={i} value={i}>{date(fit.expiry)} · {fit.cycle}</option>)}
      </select>
      <select aria-label="Quote leg" value={leg} onChange={e=>pick(Number(e.target.value))}>
        {f.nodes.map((q,i)=><option key={q.contract} value={i}>{num(q.strike,0)} {q.side}{q.holdout?" · Held out":""}</option>)}
      </select>
      <span>{n.holdout?"Held out":"Training"} · At least {num(n.size_lots,0)} lots on each side</span>
    </div>
    <div className="mn-vol-stats mn-quote-fit">
      <Stat label="Bid / ask">{price(n.bid)} / {price(n.ask)}</Stat>
      <Stat label="Mid / fitted IV">{pct(n.mid_iv)} / {pct(n.fitted_iv)}</Stat>
      <Stat label="Mid / theoretical">{price(n.mid)} / {price(n.fitted_price)}</Stat>
      <Stat label="Model − mid">{price(n.residual)}</Stat>
      <Stat label="Quote band"><span className={inside?"":"mn-wings"}>{inside?"Inside spread":"Outside spread"}</span></Stat>
    </div>
    <div className="mn-vol-summary">
      <span>Held-out RMSE {price(f.test_rmse)} · {misses}/{f.nodes.length} outside spread</span>
      <span>{n.violations.length?n.violations.join(", "):"C − P "+price(n.parity_target)+" · band "+price(n.parity_low)+" to "+price(n.parity_high)}</span>
    </div>
    <details className="mn-vol-details">
      <summary>Fit diagnostics and assumptions</summary>
      <p>{n.contract} · Bid IV {pct(n.bid_iv)} · Ask IV {pct(n.ask_iv)} · Weight {pct(n.weight)} ·
        ATM IV sensitivity {num(n.atm_sensitivity,5)} per unit of mid IV at fixed weights.</p>
      <p>Weighted squared error {f.objective.toExponential(4)} · Normal matrix condition {num(f.condition,3)} ·
        ATM IV at all bids {pct(f.bid_stress)} · at all asks {pct(f.ask_stress)}. These are separate refits.</p>
      <p>Minimum calendar change in total variance {r.min_calendar_change.toExponential(5)} at ln(K/F) {pct(r.min_calendar_k)}.
        {r.flags.length===0?" No violations detected in the tested parity, strike and calendar checks.":""}
        Finite strike checks cannot rule out violations between points.</p>
      <p>Two synthetic books share one cutoff. Dots in the days column mark quoted maturities.
        The fit uses both sides of 16 strikes per expiry and reserves five pairs for testing.
        Total variance is quadratic in 100 × ln(K/F), weighted by available lots divided by squared variance width.
        Interpolation is linear in total variance at fixed ln(K/F), within both strike ranges.</p>
      <p>Carry uses {pct(r.rate)} continuously compounded interest and {pct(r.dividend)} dividend yield on ACT/365F.
        The move proxy is spot × ATM IV × √years. The 25Δ measures use spot delta.
        Risk reversal is call IV less put IV. Butterfly is their mean less ATM IV.
        These are model estimates. Residuals do not establish a trading opportunity.</p>
      <p>Study {study.id} · Source {study.source}</p>
    </details>
  </>;
}

export function VolatilityLab({anchor,selected,close}:{anchor:Snapshot;selected:Leg;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [study,show]=useState<Study>();
  const [attempt,retry]=useState(0);
  const [problem,fail]=useState("");
  useEffect(()=>{
    const el=dialog.current!;
    el.showModal();
    return ()=>el.close();
  },[]);
  useEffect(()=>{
    let running=true;
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),30000);
    loadStudy(anchor,controller.signal).then(data=>{
      if(running)show(data);
    }).catch(e=>{
      if(running)fail(e instanceof Error && e.name==="Error"?e.message:"Study unavailable or inconsistent.");
    }).finally(()=>clearTimeout(timer));
    return ()=>{running=false;controller.abort();clearTimeout(timer);};
  },[anchor,attempt]);
  return <dialog className="mn-log mn-chart mn-vol" aria-labelledby="mn-vol-title" ref={dialog} onCancel={close}>
    <div className="mn-log-title">
      <h2 id="mn-vol-title">Volatility lab</h2><span>Synthetic fit · No orders</span>
      <button aria-label="Close volatility lab" onClick={close}><X size={17}/></button>
    </div>
    {problem?<p role="alert">{problem} <button onClick={()=>{fail("");retry(attempt+1);}}>Retry study</button></p>:
      study?<StudyView study={study} initialIndex={anchor.chain.legs.indexOf(selected)}
        initialCycle={anchor.chain.cycle==="weekly"?0:1}/>:<p role="status">Verifying both expiries…</p>}
  </dialog>;
}
