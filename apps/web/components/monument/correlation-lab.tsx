"use client";

import { useEffect, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import type { Snapshot } from "@/lib/monument";
import { correlationExport, defaultStudy, fetchCorrelation, type Correlation, type Frame, type Settings,
  type Study, type Term } from "@/lib/monument-correlation";

const value=(n:number|null,d=3)=>n===null?"—":n.toFixed(d);
const pct=(n:number|null,d=2)=>n===null?"—":value(100*n,d)+"%";
const clock=(s:string)=>s.slice(11,19);
const sci=(n:number|null)=>n===null?"—":n.toExponential(4);
const maturities=["Weekly","12 days","Monthly"];
const views=["Overview","Pair matrix","Equal-stock simulator"];
const diagnostic=(n:number|null,flags:string[])=>value(n)+(flags.length?" · invalid":"");
const stresses={base:"Complete",stale:"Stale SIM-01 call",late:"Late SIM-01 close",high_index:"Excess index IV"};

function History({frames,at,term,choose}:{frames:Frame[];at:number;term:number;choose:(i:number)=>void}){
  const rows=frames.map(f=>f.terms[term]);
  const lines=[{name:"Implied",key:"implied",color:"var(--ce)"},{name:"Realized",key:"matched_realized",color:"var(--pe)"}] as const;
  const data=lines.flatMap(l=>rows.map(r=>r[l.key]).filter((v):v is number=>v!==null));
  const low=Math.floor(Math.min(...data)*10)/10,high=Math.max(low+.1,Math.ceil(Math.max(...data)*10)/10);
  const x=(i:number)=>58+91*i,y=(v:number)=>134-115*(v-low)/(high-low);
  return <section aria-label="Correlation history">
    <div className="mn-b-name"><strong>Pair correlation</strong>
      {lines.map(l=><span key={l.key} style={{color:l.color}}>● {l.name}</span>)}<em>UTC</em></div>
    <svg viewBox="0 0 555 163" role="img" aria-label="Implied and matched realized correlation by minute">
      {[low,(low+high)/2,high].map(v=><g key={v}>
        <path d={"M42 "+y(v)+"H545"} stroke="var(--line)"/>
        <text x="33" y={y(v)+4} textAnchor="end">{value(v,2)}</text></g>)}
      <path d={"M"+x(at)+" 8V138"} stroke="var(--gold)" strokeDasharray="3 3"/>
      {lines.map(l=><g key={l.key} stroke={l.color} fill={l.color}>
        {rows.map((r,i)=>{
          const v=r[l.key],prev=rows[i-1]?.[l.key];
          return v===null?null:<g key={i}>
            {prev!=null&&<line x1={x(i-1)} y1={y(prev)} x2={x(i)} y2={y(v)} strokeWidth="2"/>}
            <circle cx={x(i)} cy={y(v)} r={i===at?4:2.5}/></g>;
        })}
      </g>)}
      {frames.map((f,i)=><g key={f.end} onClick={()=>choose(i)} style={{cursor:"pointer"}}>
        <text x={x(i)} y="156" textAnchor="middle">{clock(f.end).slice(0,5)}</text>
        <rect x={x(i)-40} y="0" width="80" height="161" fill="transparent">
          <title>{clock(f.end)+" UTC · Implied "+value(rows[i].implied,5)+" · Realized "+value(rows[i].matched_realized,5)}</title>
        </rect></g>)}
    </svg>
  </section>;
}

function Diagnostics({frame,term,study}:{frame:Frame;term:Term;study:Study}){
  const r=frame.risk;
  return <details><summary>Variance, quote sensitivity and calculation record</summary>
    <div className="mn-c-columns">
      <div>
        <table aria-label="Variance decomposition">
          <thead><tr><th>Variance</th><th>Annual IV²</th><th>One minute</th></tr></thead>
          <tbody>
            <tr><td>Diagonal</td><td>{value(term.diagonal,7)}</td><td>{sci(r.diagonal)}</td></tr>
            <tr><td>Off-diagonal</td><td>{value(term.cross,7)}</td><td>{sci(r.cross)}</td></tr>
            <tr><td>Total</td><td>{term.index_iv?value(term.index_iv[1]**2,7):"—"}</td><td>{sci(r.variance)}</td></tr>
            <tr><td>Pair denominator</td><td>{value(term.denominator,7)}</td><td>—</td></tr>
          </tbody>
        </table>
        <p>Direct sample portfolio variance {sci(r.direct_sample_variance)}. Realized pair average with historical volatilities {value(r.average)}.
          Weighted dispersion of 20-minute returns {pct(r.return_dispersion,4)} and minute volatilities {pct(r.volatility_dispersion,4)}.</p>
      </div>
      <div>
        <table aria-label="Implied correlation sensitivities"><thead><tr><th>Alternative inputs</th><th>Raw correlation</th></tr></thead>
          <tbody>
            <tr><td>Index bid · stocks ask</td><td>{diagnostic(term.bid_scenario,term.bid_flags)}</td></tr>
            <tr><td>Index ask · stocks bid</td><td>{diagnostic(term.ask_scenario,term.ask_flags)}</td></tr>
            <tr><td>Equal weights · same index</td><td>{diagnostic(term.equal_weight,term.equal_flags)}</td></tr>
          </tbody></table>
        <p>Quote ages {value(term.age_min_ms,0)}–{value(term.age_max_ms,0)} ms including rejected quotes.
          Scenarios measure sensitivity only. Equal weights change the basket.</p>
      </div>
    </div>
    <p>Annualized forward-ATM calls use zero dividends, ACT/365F and a constant rate in a separate synthetic book.
      Calls need a positive bid, uncrossed spread ≤10% of mid, size ≥1 and receipt by cutoff with age ≤3 seconds.
      The 12-day point interpolates total variance σ²T inside both expiries. No variance strip or extrapolation.</p>
    <p>Implied ρ = (index variance − diagonal) / sum of off-diagonal exposures. Each exposure is opening float weight × stock IV.
      Realized ρ uses those same pair weights on 20 trailing one-minute simple returns. Shrinkage reduces off-diagonal covariance by 25%.
      The spread compares forward and trailing windows and has no predictive validation.</p>
    <p>Calculation {study.source} · Window {frame.inputs}</p>
    <table aria-label="Minute correlations"><thead><tr><th>UTC</th><th>Weekly IV proxy / realized</th><th>12-day proxy / realized</th><th>Monthly proxy / realized</th></tr></thead>
      <tbody>{study.frames.map(f=><tr key={f.end}><td>{clock(f.end)}</td>{f.terms.map(t=>
        <td key={t.expiry}>{value(t.implied,6)} / {value(t.matched_realized,6)}</td>)}</tr>)}</tbody></table>
  </details>;
}

function Overview({study,at,choose,term,setTerm}:{study:Study;at:number;choose:(i:number)=>void;term:number;setTerm:(i:number)=>void}){
  const [asset,pick]=useState(0);
  const f=study.frames[at], t=f.terms[term],selected=study.assets[asset],quote=t.stock_ivs[asset];
  return <>
    <div className="mn-c-columns">
      <History frames={study.frames} at={at} term={term} choose={choose}/>
      <section>
        <div className="mn-b-name"><strong>Term structure</strong><em>Forward ATM · Annual IV</em></div>
        <table aria-label="Maturities"><thead><tr><th>Expiry</th><th>Index</th><th>Stocks</th><th>Implied ρ</th><th>Realized ρ</th><th>Spread</th></tr></thead>
          <tbody>{f.terms.map((s,i)=><tr key={s.expiry} data-active={term===i}>
            <td><button aria-pressed={term===i} onClick={()=>setTerm(i)}>{maturities[i]}</button></td>
            <td>{pct(s.index_iv?.[1]??null)}</td><td>{pct(s.weighted_iv)}</td>
            <td>{value(s.implied)}</td><td>{value(s.matched_realized)}</td><td>{value(s.spread)}</td>
          </tr>)}</tbody>
        </table>
        <p>{t.interpolated?"Interpolated total variance":"Quoted maturity"} · {t.expiry.slice(0,10)} {clock(t.expiry)} UTC</p>
        <p>Matched pair weights use stock IVs at each maturity. Only complete baskets qualify.</p>
      </section>
    </div>
    <div className="mn-c-columns">
      <section>
        <div className="mn-b-name"><strong>Stock IV</strong>50 fictional members<em>Annual · 20–30% scale</em></div>
        <div className="mn-b-tiles">{study.assets.map((a,i)=>{
          const v=t.stock_ivs[i]?.[1],shade=v?Math.min(60,10+500*Math.max(0,v-.2)):0;
          return <button key={a.symbol} aria-label={a.symbol} aria-pressed={asset===i} onClick={()=>pick(i)}
            style={{background:"color-mix(in srgb,var(--ce) "+shade+"%,var(--bg))"}}
            title={a.symbol+" · "+a.sector+" · "+pct(v??null,4)}><small>{a.symbol.slice(-2)}</small>{pct(v??null,1)}</button>;
        })}</div>
        <p>{selected.symbol} · {selected.sector} · Weight {pct(selected.weight,1)} · Bid / mid / ask IV {quote?quote.map(x=>pct(x)).join(" / "):"unavailable"}</p>
      </section>
      <section>
        <div className="mn-b-name"><strong>Sector dispersion</strong><em>Within each sector</em></div>
        <table aria-label="Sector dispersion">
          <thead><tr><th>Sector</th><th>Mean IV</th><th>IV spread</th><th>20m return σ</th><th>1m vol σ</th></tr></thead>
          <tbody>{Array.from(new Set(study.assets.map(a=>a.sector))).sort().map(s=>{
            const g=t.sectors.find(a=>a.name===s),r=f.risk.sectors.find(a=>a.name===s);
            return <tr key={s} data-active={s===selected.sector}><td>{s}</td>
              <td>{pct(g?.average_iv??null)}</td><td>{pct(g?.dispersion??null)}</td>
              <td>{pct(r?.return_dispersion??null,3)}</td><td>{pct(r?.volatility_dispersion??null,3)}</td></tr>;
          })}</tbody>
        </table>
        <p>Weighted standard deviations across members. The IV spread uses annualized volatilities.</p>
      </section>
    </div>
    <Diagnostics study={study} term={t} frame={f}/>
  </>;
}

function Matrix({study,frame}:{study:Study;frame:Frame}){
  const canvas=useRef<HTMLCanvasElement>(null);
  const [row,setRow]=useState(0),[col,setCol]=useState(1);
  const {matrix,risk:r}=frame;
  const assets=study.assets;
  useEffect(()=>{
    const ctx=canvas.current?.getContext("2d");
    if(!ctx||!matrix)return;
    ctx.clearRect(0,0,600,600);
    matrix.correlation.forEach((line,y)=>line.forEach((v,x)=>{
      ctx.fillStyle=v>=0?"#68c4ef":"#c2a2fa";
      ctx.globalAlpha=.04+.96*Math.min(1,Math.abs(v));
      ctx.fillRect(x*12,y*12,11,11);
    }));
    ctx.globalAlpha=1;
    ctx.strokeStyle="#edb95e";
    ctx.lineWidth=2;
    ctx.strokeRect(col*12-1,row*12-1,13,13);
  },[matrix,row,col]);
  if(!matrix)return <p role="status">Matrix unavailable. Missing minute closes for {r.missing.join(", ")}. No pair deletion.</p>;
  const options=assets.map((a,i)=><option key={a.symbol} value={i}>{a.symbol}</option>);
  return <div className="mn-c-map">
    <canvas ref={canvas} width={600} height={600} aria-label="Realized correlation heatmap"
      onClick={e=>{
        const rect=e.currentTarget.getBoundingClientRect();
        setCol(Math.min(49,Math.floor((e.clientX-rect.left)/rect.width*50)));
        setRow(Math.min(49,Math.floor((e.clientY-rect.top)/rect.height*50)));
      }}/>
    <section>
      <div className="mn-b-name"><strong>Realized correlation</strong><em>50 × 50</em></div>
      <p>SIM-01 to SIM-50 on both axes, starting at the upper left. Select a cell or choose two names.</p>
      <div className="mn-c-scale"><span>−1</span><i/><span>+1</span></div>
      <div className="mn-c-tools">
        <label>Row<select aria-label="Row" value={row} onChange={e=>setRow(+e.target.value)}>{options}</select></label>
        <label>Column<select aria-label="Column" value={col} onChange={e=>setCol(+e.target.value)}>{options}</select></label>
      </div>
      <div className="mn-b-metrics mn-b-check" aria-live="polite">
        <span>Correlation<b>{value(matrix.correlation[row][col],6)}</b></span>
        <span>Covariance · 1 min<b>{sci(matrix.covariance[row][col])}</b></span>
        <span>Matrix rank<b>{r.rank} / 50</b></span>
        <span>Min eigenvalue<b>{value(r.min_eigenvalue,5)}</b></span>
      </div>
      <p>{study.request.shrink?"25% diagonal shrinkage retains sample variances and scales pair covariances by 0.75.":
        "The sample matrix is singular. Twenty returns provide at most 19 independent directions after centering."}</p>
      <p>{clock(frame.start)}–{clock(frame.end)} UTC · {pct(r.coverage)} weight observed. Covariance uses sample units per minute. Rank and eigenvalue refer to the correlation matrix.</p>
      <details><summary>View all pairs for {assets[row].symbol}</summary>
        <table aria-label="Selected row"><thead><tr><th>Column</th><th>Sector</th><th>Minute σ</th><th>Covariance</th><th>Correlation</th></tr></thead>
          <tbody>{assets.map((a,j)=><tr key={a.symbol} data-active={j===col}>
            <td>{a.symbol}</td><td>{a.sector}</td><td>{pct(r.stock_sigma[j],5)}</td>
            <td>{sci(matrix.covariance[row][j])}</td><td>{value(matrix.correlation[row][j],6)}</td>
          </tr>)}</tbody>
        </table>
      </details>
    </section>
  </div>;
}

type Load=(r:Settings)=>void;
function Simulator({study,load}:{study:Study;load:Load}){
  const {curve:c,request:r}=study,s=r.simulation;
  const [count,setCount]=useState(String(s.names)),[vol,setVol]=useState(String(s.volatility_pct));
  const [rho,setRho]=useState(String((s.rho_bp??0)/10000)),[bound,setBound]=useState(s.names>1&&s.rho_bp===null);
  const n=Number(count),one=n===1,lower=n>1?Math.ceil(-10000/(n-1)):-10000;
  const valid=(v:string,min:number,max:number)=>v!==""&&Number.isInteger(+v)&&+v>=min&&+v<=max;
  const bp=Math.round(Number(rho)*10000);
  const ok=valid(count,1,200)&&valid(vol,0,100)&&(one||bound||
    (rho!==""&&bp>=lower&&bp<=10000&&Number(rho)===bp/10000));
  const scale=Math.max(.01,s.volatility_pct/100);
  const x=(v:number)=>56+500*(v-c.lower!)/(1-c.lower!), y=(v:number)=>226-202*v/scale;
  return <div className="mn-c-sim">
    <form onSubmit={e=>{
      e.preventDefault();
      if(ok)load({...r,simulation:{names:n,volatility_pct:+vol,rho_bp:one||bound?null:bp}});
    }}>
      <div className="mn-b-name"><strong>Equal stocks</strong><em>Theoretical</em></div>
      <label>Stock count<input type="number" min={1} max={200} required value={count} onChange={e=>setCount(e.target.value)}/></label>
      <label>Stock volatility (%)<input type="number" min={0} max={100} required value={vol} onChange={e=>setVol(e.target.value)}/></label>
      <label>Common correlation<input type="number" required min={lower/10000} max={1} step={.0001} value={rho}
        disabled={one||bound} onChange={e=>setRho(e.target.value)}/></label>
      <label><input type="checkbox" checked={!one&&bound} disabled={one} onChange={e=>setBound(e.target.checked)}/> Exact negative bound</label>
      {one?<p>A single stock has no pairs.</p>:<p>Use {lower/10000} to 1 with up to four decimal places, or select the exact lower bound.</p>}
      {!ok&&<p role="alert">Check the input range and the minimum feasible correlation.</p>}
      <button className="mn-b-open" type="submit" disabled={!ok}>Run simulation</button>
    </form>
    <section>
      <div className="mn-b-name"><strong>Index volatility · {pct(c.sigma,4)}</strong><em>Last applied inputs</em></div>
      <p>{s.names} stocks · {s.volatility_pct}% each · {c.rho===null?"No pair correlation":"ρ = "+value(c.rho,6)+" · Lower bound "+value(c.lower,6)}</p>
      {c.rho===null?<p>With one name the index inherits its entire volatility.</p>:
        <svg viewBox="0 0 589 265" role="img" aria-label="Index volatility versus common correlation">
          {[0,.25,.5,.75,1].map(j=><g key={j}><path d={"M56 "+y(j*scale)+"H556"} stroke="var(--line)"/>
            <text x="47" y={y(j*scale)+4} textAnchor="end">{pct(scale*j,1)}</text>
            <text x={56+500*j} y="245" textAnchor="middle">{value(c.sensitivity[100*j][0],3)}</text></g>)}
          <polyline fill="none" stroke="var(--ce)" strokeWidth="2.5" points={c.sensitivity.map(([a,b])=>x(a)+","+y(b)).join(" ")}/>
          <circle cx={x(c.rho)} cy={y(c.sigma)} r="5" fill="var(--gold)"/>
          <text x="306" y="263" textAnchor="middle">Common correlation</text>
        </svg>}
      <p>σ index = σ stock × √((1 + (N − 1)ρ) / N). Each stock carries weight 1/N, the same volatility and a shared pair correlation.
        Summing N diagonal and N(N − 1) off-diagonal terms gives the curve. Below −1/(N − 1), the implied variance would be negative.</p>
      {c.sensitivity.length>0&&<details><summary>View sensitivity values</summary>
        <table aria-label="Volatility sensitivity"><thead><tr><th>Common correlation</th><th>Index volatility</th></tr></thead>
          <tbody>{c.sensitivity.map(([a,b])=><tr key={a}><td>{value(a,6)}</td><td>{pct(b,5)}</td></tr>)}</tbody></table></details>}
    </section>
  </div>;
}

export function CorrelationLab({anchor,restore,close}:{anchor:Snapshot;restore?:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [task,setTask]=useState<{target:Settings|string}>({target:restore??defaultStudy(anchor.id)});
  const [{saved,error},update]=useState<{saved?:Correlation;error?:string}>({});
  const [tab,select]=useState(0),[at,choose]=useState(5),[term,setTerm]=useState(anchor.chain.cycle==="weekly"?0:2);
  function load(target:Settings|string){
    update({});
    setTask({target});
    choose(5);
  }
  useEffect(()=>{
    const modal=dialog.current!;
    modal.showModal();
    return ()=>modal.close();
  },[]);
  useEffect(()=>{
    let active=true;
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),30000);
    fetchCorrelation(anchor,task.target,controller.signal).then(result=>{
      if(!active)return;
      const url=new URL(window.location.href);
      url.searchParams.set("correlation",result.id);
      window.history.replaceState(window.history.state,"",url);
      update({saved:result});
    }).catch(e=>{
      if(active)update({error:e instanceof Error&&e.name==="Error"?e.message:"Unavailable or inconsistent correlation study."});
    }).finally(()=>clearTimeout(timeout));
    return ()=>{active=false;controller.abort();clearTimeout(timeout);};
  },[anchor,task]);
  const study=saved?.body,r=study?.request,f=study?.frames[at],t=f?.terms[term];
  return <dialog ref={dialog} className="mn-log mn-breadth mn-c" aria-labelledby="mn-c-title"
    onCancel={e=>{e.preventDefault();close();}}>
    <div className="mn-log-title">
      <h2 id="mn-c-title">Correlation lab</h2><span>Synthetic ATM proxy · No signal · Execution disabled</span>
      {saved&&<a download href={correlationExport(saved.id)}><Download size={14}/> Export study</a>}
      <button aria-label="Close correlation" onClick={close}><X size={16}/></button>
    </div>
    {error?<p role="alert">{error} <button onClick={()=>load(task.target)}>Retry study</button>
      <button onClick={()=>load(defaultStudy(anchor.id))}>Rebuild from snapshot</button></p>:
    saved&&study&&f&&r&&t?<div>
      <div className="mn-c-tools">
        <div className="mn-tabs">{views.map((name,i)=>
          <button key={name} aria-pressed={tab===i} onClick={()=>select(i)}>{name}</button>)}</div>
        {tab!==2&&<>
          <select aria-label="Member scenario" value={r.shape} onChange={e=>load({...r,shape:e.target.value as Settings["shape"]})}>
            <option value="broad">Broad move</option><option value="concentrated">Concentrated move</option>
          </select>
          <select aria-label="Quote stress" value={r.stress} onChange={e=>load({...r,stress:e.target.value as Settings["stress"]})}>
            {Object.entries(stresses).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select>
          <select aria-label="Covariance method" value={r.shrink?"shrink":"sample"} onChange={e=>load({...r,shrink:e.target.value==="shrink"})}>
            <option value="sample">Sample covariance</option><option value="shrink">25% shrinkage</option>
          </select>
          <select aria-label="Observation UTC" value={at} onChange={e=>choose(+e.target.value)}>
            {study.frames.map((h,i)=><option key={h.end} value={i}>{clock(h.end)} UTC</option>)}
          </select>
        </>}
      </div>
      {tab===2?<Simulator study={study} load={load}/>:<>
        <div className="mn-b-metrics mn-b-check" aria-label="Correlation estimates">
          <span>{maturities[term]} · Index IV<b>{pct(t.index_iv?.[1]??null)}</b></span>
          <span>Weighted stock IV<b>{pct(t.weighted_iv)}</b></span>
          <span>Implied ρ<b>{value(t.implied,4)}</b></span>
          <span>Matched realized ρ<b>{value(t.matched_realized,4)}</b></span>
          <span>Implied − realized<b>{value(t.spread,4)}</b></span>
          <span>Stock coverage<b>{t.observed} / 50 · {pct(t.coverage,1)}</b></span>
        </div>
        {!!t.flags.length&&<p role="status">{t.excluded.length?
          t.excluded.map(e=>e.name+" "+e.reason).join(", ")+". Full estimate unavailable. No missing weight was redistributed.":
          "Raw ρ "+value(t.raw,5)+" rejected · "+t.flags.map(x=>x.replaceAll("_"," ")).join(" · ")}</p>}
        {tab===1?<Matrix study={study} frame={f}/>:<Overview study={study} at={at} choose={choose} term={term} setTerm={setTerm}/>}
      </>}
    </div>:<p role="status">Verifying the snapshot, prices and quote clocks…</p>}
  </dialog>;
}
