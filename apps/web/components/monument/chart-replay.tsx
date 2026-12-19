"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Pause, Play, RotateCcw, X } from "lucide-react";
import { chartLink, chartStudy, fetchFrame, tapeExport, type Bar, type Cursor, type Frame,
  type Latency, type Stream, type View } from "@/lib/monument-tape";
import type { Snapshot } from "@/lib/monument";
import { ForecastLab } from "./forecast-lab";
import { DecisionReplay } from "./decision-replay";
import { MomentumLab } from "./momentum-lab";

const value = (n?:number|null) => n == null ? "—" : n.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const clock = (s:string) => s.slice(11,16);
const exact = (s:string) => s.slice(11,-1).replace(/000$/,"");
const dateLabel = (s:string) => new Date(s).toLocaleDateString("en-GB",{day:"2-digit",month:"short",year:"numeric",timeZone:"UTC"});

function Plot({ rows, stream, title, cursor, inspect, averages }: {
  rows:Bar[]; stream:Stream; title:string; cursor:number; inspect:(i:number)=>void; averages:boolean;
}) {
  const panel = useRef<SVGSVGElement>(null);
  const [{width,height},resize] = useState({width:840,height:193});
  useEffect(()=>{
    const observer=new ResizeObserver(([{contentRect}])=>resize({
      width:Math.max(230,Math.round(contentRect.width)),height:Math.round(contentRect.height),
    }));
    if(panel.current)observer.observe(panel.current);
    return ()=>observer.disconnect();
  },[]);
  const prices=rows.flatMap(row=>{
    const c=row[stream];
    return c?[c.low,c.high,...(averages?[c.twap,c.ema20].filter((v):v is number=>v!==null):[])]:[];
  });
  const low=prices.length?Math.min(...prices):0, high=prices.length?Math.max(...prices):1;
  const range=high-low || Math.max(0.01,high*.001);
  const top=high+range*.06, bottom=low-range*.06;
  const y=(p:number)=>8+(height-33)*(top-p)/(top-bottom);
  const plotWidth=width-78, step=plotWidth/rows.length;
  const x=(i:number)=>6+(i+.5)*step;
  const current=rows[cursor][stream];
  const targets=[top,(top+bottom)/2,bottom];
  return <figure className="mn-plot">
    <figcaption>
      <strong>{title}</strong>
      {current?<div>{([["O",current.first],["H",current.high],["L",current.low],["C",current.last]] as const)
        .map(([key,number])=><span key={key}>{key} <b>{value(number)}</b></span>)}</div>:
        <span className="mn-late">Missing at close</span>}
      {averages && <div><span className="mn-ema">EMA20 {value(current?.ema20)}</span>
        <span className="mn-twap">TWAP {value(current?.twap)}</span></div>}
    </figcaption>
    <svg ref={panel} role="img" aria-label={title+" · "+rows.length+" closed bars"} width="100%" height="193"
      viewBox={"0 0 "+width+" "+height} onPointerMove={e=>{
        const box=e.currentTarget.getBoundingClientRect();
        const point=(e.clientX-box.left)*width/box.width;
        if(point>=6 && point<6+plotWidth)inspect(Math.floor((point-6)/step));
      }}>
      {targets.map(level=><g key={level}><line x1="6" x2={plotWidth+6} y1={y(level)} y2={y(level)}
        stroke="var(--line)" strokeDasharray="3 4"/>
        <text textAnchor="end" x={width-3} y={y(level)+4}>{value(level)}</text></g>)}
      <rect x={x(cursor)-step/2} y={3} width={step} height={height-25} fill="var(--gold)" opacity=".09"/>
      {rows.map((row,i)=>{
        const c=row[stream], cx=x(i), w=Math.min(19,Math.max(1,step*.58));
        if(!c)return <g key={row.end}><title>No complete bar by {clock(row.end)} UTC</title>
          <line x1={cx} x2={cx} y1="7" y2={height-25} stroke="var(--warn)" strokeDasharray="2 5"/>
          <text x={cx} y={(height-15)/2} textAnchor="middle" className="mn-gap">×</text></g>;
        const color=c.last===c.first?"var(--muted)":c.last>c.first?"var(--ok)":"var(--down)";
        const previous=rows[i-1]?.[stream];
        return <g key={row.end}>
          <title>{clock(row.end)+" UTC · O "+value(c.first)+" H "+value(c.high)+" L "+value(c.low)+" C "+value(c.last)}</title>
          <line x1={cx} x2={cx} y1={y(c.high)} y2={y(c.low)} stroke={color}/>
          <rect x={cx-w/2} width={w} y={y(Math.max(c.first,c.last))} height={Math.max(1,Math.abs(y(c.first)-y(c.last)))} fill={color}/>
          {averages && previous && (["ema20","twap"] as const).map(k=>previous[k]!==null && c[k]!==null?
            <line key={k} x1={x(i-1)} x2={cx} y1={y(previous[k])} y2={y(c[k])}
              stroke={k==="ema20"?"var(--ce)":"var(--pe)"} strokeWidth={1.6}/>:null)}
        </g>;
      })}
      <line x1={x(cursor)} x2={x(cursor)} y1="3" y2={height-23} stroke="var(--gold)" strokeDasharray="4 3"/>
      <text x={6} y={height-6}>{clock(rows[0].start)}</text>
      {rows.length>3 && <text textAnchor="middle" x={plotWidth/2+6} y={height-6}>{clock(rows[Math.floor(rows.length/2)].start)}</text>}
      <text textAnchor="end" x={plotWidth+6} y={height-6}>{clock(rows[rows.length-1].end)}</text>
    </svg>
    <p>{current ? "Last mark "+exact(current.last_event)+" · Received through "+exact(current.received)+" UTC" :
      "Incomplete inputs at the minute deadline. No price carried forward."}</p>
  </figure>;
}

export function ChartReplay({anchor, initial, close}:{
  anchor:Snapshot; initial:View; close:()=>void;
}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const [view,setView]=useState(initial);
  const [pending,request]=useState<{target:Cursor|Latency}>({target:initial.cursor??"regular"});
  const [frame,show]=useState<Frame>();
  const [busy,loading]=useState(true);
  const [problem,fail]=useState("");
  const [speed,setSpeed]=useState(1);
  const [playing,play]=useState(false);
  const [averages,overlay]=useState(true);
  const [focus,selectMinute]=useState(initial.focus);
  const [study,openStudy]=useState(()=>{
    if(!initial.cursor)return;
    const url=new URL(window.location.href), name=chartStudy(url,initial.cursor);
    return name?{name,id:url.searchParams.get(name)!}:undefined;
  });
  function closeStudy(){
    const url=new URL(window.location.href);
    if(study)url.searchParams.delete(study.name);
    url.searchParams.delete("attribution");
    window.history.replaceState(window.history.state,"",url);
    openStudy(undefined);
  }
  useEffect(()=>{
    const modal=dialog.current!;
    modal.showModal();
    return ()=>modal.close();
  },[]);
  useEffect(()=>{
    let current=true;
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),30000);
    fetchFrame(anchor,initial.name,pending.target,controller.signal).then(f=>{
      if(!current)return;
      show(f);
      if(f.minute===60)play(false);
    }).catch(e=>{
      if(!current)return;
      play(false);
      fail(e instanceof Error && e.name==="Error"?e.message:"Chart data unavailable or inconsistent.");
    }).finally(()=>{clearTimeout(timer);if(current)loading(false);});
    return ()=>{current=false;clearTimeout(timer);controller.abort();};
  },[anchor,initial.name,pending]);
  useEffect(()=>{
    if(!frame||problem||busy)return;
    const save=()=>{
      const url=chartLink(new URL(window.location.href),{...view,focus,cursor:{id:frame.id,minute:frame.minute}});
      window.history.replaceState(window.history.state,"",url);
    };
    // Coalesce pointer movement so it cannot flood browser history writes.
    if(!focus){save();return;}
    const timer=setTimeout(save,150);
    return ()=>clearTimeout(timer);
  },[frame,view,problem,busy,focus]);
  const go=useCallback((target:Cursor|Latency)=>{
    if(typeof target==="object" || frame?.minute!==30)selectMinute(undefined);
    loading(true);
    fail("");
    request({target});
  },[frame?.minute]);
  useEffect(()=>{
    if(!playing||!frame||busy||problem||frame.minute>=60)return;
    const timer=setTimeout(()=>go({id:frame.id,minute:frame.minute+1}),1000/speed);
    return ()=>clearTimeout(timer);
  },[playing,frame,speed,busy,problem,go]);
  function seek(minute:number){
    play(false);
    if(frame)go({id:frame.id,minute:Math.min(60,Math.max(1,minute))});
  }
  function update(change:Partial<View>){
    setView({...view,...change});
  }
  const visible=frame && !problem ? frame : undefined;
  const rows=visible?(view.width===1?visible.minutes:visible.five).slice(-view.zoom/view.width):[];
  const offset=visible?Math.floor(visible.minute/view.width)-rows.length:0;
  const index=focus?Math.floor((focus-1)/view.width)-offset:-1;
  const cursor=index>=0 && index<rows.length?index:rows.length-1;
  const inspect=(i:number)=>selectMinute((offset+i+1)*view.width);
  const selected=rows[cursor];
  const model=visible?.model;
  return <dialog ref={dialog} className="mn-log mn-chart" aria-labelledby="mn-chart-title" onCancel={close}>
    <div className="mn-log-title">
      <h2 id="mn-chart-title">Linked charts</h2><span>Simulated marks · No orders</span>
      <button className="mn-forecast-open" disabled={busy||!visible} onClick={()=>{
        play(false);
        openStudy({name:"momentum",id:""});
      }}>Momentum &amp; activity</button>
      <button className="mn-forecast-open" disabled={busy||!visible} onClick={()=>{
        play(false);
        openStudy({name:"forecast",id:""});
      }}>Spot forecast</button>
      <button className="mn-forecast-open" disabled={busy||!visible||visible.minute>44}
        title="Minutes 1–44 leave room for a 15-minute horizon and the exit window."
        onClick={()=>{play(false);openStudy({name:"decision",id:""});}}>CE / PE decision replay</button>
      <button aria-label="Close charts" onClick={close}><X size={17}/></button>
    </div>
    {problem && <p role="alert">{problem} <button onClick={()=>go(pending.target)}>Retry chart</button>
      <button onClick={()=>go("regular")}>Rebuild from snapshot</button></p>}
    {busy && !visible && <p role="status">Verifying synthetic replay…</p>}
    {visible && model && <>
      <div className="mn-chart-controls">
        <strong>NIFTY · {value(model.strike)} · {dateLabel(model.expiry)}</strong>
        <select aria-label="Underlying series" value={view.underlying}
          onChange={e=>update({underlying:e.target.value==="spot"?"spot":"future"})}>
          <option value="spot">Index spot</option><option value="future">Futures</option></select>
        <select aria-label="Premium series" value={view.side} onChange={e=>update({side:e.target.value==="CE"?"CE":"PE"})}>
          <option value="CE">Call · CE</option><option value="PE">Put · PE</option></select>
        <select aria-label="Chart timeframe" value={view.width} onChange={e=>update({width:Number(e.target.value) as 1|5})}>
          <option value={1}>1 min</option><option value={5}>5 min</option></select>
        <select aria-label="Chart range" value={view.zoom} onChange={e=>update({zoom:Number(e.target.value) as 15|30|60})}>
          {[15,30,60].map(n=><option key={n} value={n}>{n} min range</option>)}</select>
        <label><input type="checkbox" checked={averages} onChange={e=>overlay(e.target.checked)}/> Averages</label>
      </div>
      <div className="mn-chart-clock">
        <button title="Rewind to first close" aria-label="Restart replay" disabled={busy} onClick={()=>seek(1)}><RotateCcw size={15}/></button>
        <button aria-label="Previous minute" disabled={busy||visible.minute===1} onClick={()=>seek(visible.minute-1)}><ChevronLeft size={16}/></button>
        <button aria-label={playing?"Pause replay":"Play replay"} disabled={!playing && (busy||visible.minute===60)}
          onClick={()=>play(!playing)}>{playing?<Pause size={15}/>:<Play size={15}/>}</button>
        <button aria-label="Next minute" disabled={busy||visible.minute===60} onClick={()=>seek(visible.minute+1)}><ChevronRight size={16}/></button>
        <select aria-label="Replay speed" value={speed} onChange={e=>setSpeed(Number(e.target.value))}>
          {[1,2,4].map(n=><option value={n} key={n}>{n}×</option>)}</select>
        <input aria-label="Replay minute" type="range" min={1} max={60}
          value={busy && typeof pending.target==="object"?pending.target.minute:visible.minute}
          onChange={e=>seek(Number(e.target.value))}/>
        <output aria-label="Replay time">{clock(visible.cutoff)} UTC · {visible.minute}/60</output>
      </div>
      <div className="mn-chart-controls">
        <select aria-label="Delivery scenario" value={model.latency} disabled={busy}
          onChange={e=>{play(false);go(e.target.value as Latency);}}>
          <option value="regular">Normal receipts</option>
          <option value="delayed">Late {model.selected} mark</option>
        </select>
        {selected && <><label>Inspect <input aria-label="Inspect closed bar" type="range" min={1} max={rows.length}
          value={cursor+1} onChange={e=>inspect(Number(e.target.value)-1)}/></label>
          <output aria-label="Inspected time">{clock(selected.start)}–{clock(selected.end)} UTC</output></>}
        <span>{busy?"Updating…":dateLabel(visible.cutoff)}</span>
      </div>
      {selected ? <>
        <Plot title={view.underlying==="spot"?"NIFTY 50 · points":"Futures · "+dateLabel(model.future_expiry)+" · points"}
          rows={rows} stream={view.underlying} cursor={cursor} inspect={inspect} averages={averages}/>
        <Plot title={(view.side==="CE"?model.call:model.put)+" · ₹"} rows={rows} stream={view.side}
          cursor={cursor} inspect={inspect} averages={averages}/>
      </> : <p role="status">Waiting for the first five-minute close.</p>}
      <div className="mn-chart-foot">
        <details><summary>Model and timing</summary>
          <p>One synthetic hour from snapshot {anchor.id.slice(0,12)}. No historical prices, forecast or trade volume.
            The index starts at the snapshot spot with zero drift and {value(model.spot_vol*100)}% annual volatility.
            Futures basis decays linearly. Both premiums use {value(model.option_vol*100)}% fixed volatility from the paired mid IVs.</p>
          <p>Four samples per minute. Bars close in UTC. Late receipts leave permanent gaps.
            EMA20 starts after 20 uninterrupted closes. TWAP weights each 15-second mark equally and stops at a gap.
            One playback step advances a minute. The export contains the full simulated hour.</p>
          <p>Replay {visible.id} · Engine {visible.source}</p>
        </details>
        <a href={tapeExport(visible.id)} download><Download size={15}/> Export full simulation</a>
      </div>
      {study?.name==="momentum" && <MomentumLab frame={visible} restore={study.id} close={closeStudy}/>}
      {study?.name==="forecast" && <ForecastLab frame={visible} restore={study.id} close={closeStudy}/>}
      {study?.name==="decision" && visible.minute<=44 &&
        <DecisionReplay frame={visible} anchor={anchor} restore={study.id} close={closeStudy}/>}

    </>}
  </dialog>;
}
