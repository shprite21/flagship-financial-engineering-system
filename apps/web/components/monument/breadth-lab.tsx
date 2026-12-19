"use client";

import { useEffect, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import type { Snapshot } from "@/lib/monument";
import { breadthExport, fetchBreadth, type Breadth, type Experiment, type MemberRow } from "@/lib/monument-breadth";

const pct=(n:number|null,d=1)=>n===null?"—":(n*100).toFixed(d)+"%";
const format=(n:number|null,d=2)=>n===null?"—":n.toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d});
const clock=(s:string)=>s.slice(11,19);
const title=(s:string)=>s[0].toUpperCase()+s.slice(1).toLowerCase();
const label=["Broad move","Concentrated move"];

function Move({x,bp=false}:{x:number|null;bp?:boolean}){
  if(x===null)return <>—</>;
  const n=Math.round(x*(bp?1000000:10000))/100;
  return <span className={n>0?"positive":n<0?"negative":""}>
    {n>0?"+":""}{n.toFixed(2)}{bp?" bp":"%"}
  </span>;
}

function Summary({item,selected,onClick}:{item:Experiment;selected:boolean;onClick:()=>void}){
  const {total:t,participation,top_eight_gross_share:gross,index_return:change}=item.result;
  const heading=label[item.shape==="broad"?0:1];
  return <button className="mn-b-case" onClick={onClick} aria-label={heading} aria-pressed={selected}>
    <span className="mn-b-name"><strong>{heading}</strong> Index <Move x={change}/>
      <em>{participation==="incomplete"?"Incomplete":participation==="confirms"?"Breadth confirms":
        participation==="contradicts"?"Breadth diverges":"Mixed breadth"}</em></span>
    <span className="mn-b-bar" aria-hidden="true">
      <i style={{width:pct(t.advances/50),background:"var(--ok)"}}/>
      <i style={{width:pct(t.declines/50),background:"var(--down)"}}/>
    </span>
    <span className="mn-b-metrics">
      <span>Up / down / flat<b>{t.advances} / {t.declines} / {t.unchanged}</b></span>
      <span>Equal return<b><Move x={t.equal_return}/></b></span>
      <span>Net breadth<b>{pct(t.net_fraction)}</b></span>
      <span>Weighted net<b>{pct(t.weighted_net)}</b></span>
      <span>Top 8 · gross<b>{pct(gross)}</b></span>
    </span>
  </button>;
}

function Detail({item,row}:{item:Experiment;row:MemberRow}){
  const m=item.inputs.members.find(m=>m.symbol===row.symbol)!;
  return <section className="mn-b-detail" aria-label="Member evidence">
    <div className="mn-b-name"><strong>{m.symbol}</strong>{title(m.sector)}
      <em>{pct(row.weight)} weight</em></div>
    <div className="mn-b-pair">
      <span>Return <b><Move x={row.change}/></b></span>
      <span>Contribution <b><Move x={row.contribution} bp/></b></span>
    </div>
    {row.reason&&<p role="status">Closing trade unavailable by cutoff. Weight remains in the denominator.</p>}
    <dl>
      <dt>Start / close</dt><dd>{format(row.start)} / {format(row.last)}</dd>
      <dt>Free float shares</dt><dd>{format(m.float_shares,0)}</dd>
      <dt>Trade VWAP</dt><dd>{format(row.vwap,3)}</dd>
      <dt>Mean of five closes</dt><dd>{format(row.mean_close,3)}</dd>
      <dt>Volume / relative</dt><dd>{format(row.volume,0)} / {row.relative_volume===null?"—":format(row.relative_volume)+"×"}</dd>
      <dt>Cash per share</dt><dd>₹{format(m.cash_per_share)}</dd>
    </dl>
    <details><summary>Inspect {m.prints.length} trade records</summary>
      <p>Event and receipt times in UTC. Times before the divider belong to the reference window.</p>
      <table aria-label="Member trades"><thead><tr><th>Event</th><th>Received</th><th>Price</th><th>Qty</th></tr></thead>
        <tbody>{m.prints.map(t=><tr key={t.sequence} data-start={t.sequence===11}>
          <td>{clock(t.event)}</td><td>{t.received.slice(11,23)}</td><td>{format(t.price,4)}</td><td>{t.quantity}</td>
        </tr>)}</tbody></table>
      <p>Known {m.known} · Eligible {m.valid_from} to {m.valid_until}. Input {row.source}</p>
    </details>
  </section>;
}

function Matrix({item}:{item:Experiment}){
  const [symbol,select]=useState("SIM-01");
  const [basis,choose]=useState<"return"|"contribution">("return");
  const r=item.result;
  const picked=r.members.find(m=>m.symbol===symbol)!;
  return <div className="mn-b-main">
    <section aria-label="Constituent heatmap">
      <div className="mn-b-name">
        <strong>{title(item.shape)} · Members by sector</strong><span>{r.total.observed}/50 observed</span>
        <div className="mn-tabs">
          <button aria-pressed={basis==="return"} onClick={()=>choose("return")}>Return</button>
          <button aria-pressed={basis==="contribution"} onClick={()=>choose("contribution")}>Contribution</button>
        </div>
      </div>
      <div className="mn-b-matrix">
        <div className="mn-b-sector mn-b-labels"><span>Sector</span>
          <span>{basis==="return"?"Five-minute return (%)":"Contribution (bp)"}</span>
          <span>Up</span><span>Impact</span></div>
        {r.sectors.map(s=><div className="mn-b-sector" key={s.name}>
          <b>{title(s.name)}</b>
          <div className="mn-b-tiles">{r.members.filter(m=>m.sector===s.name).map(m=>{
            const x=basis==="return"?m.change:m.contribution;
            const val=x===null?"—":(x*(basis==="return"?100:10000)).toFixed(2);
            const magnitude=x===null?0:Math.min(.34,.075+Math.abs(x)*(basis==="return"?16:270));
            return <button key={m.symbol} aria-label={m.symbol+" "+title(s.name)} aria-pressed={m.symbol===symbol}
              style={{background:x===null||x===0?"var(--raised)":x>0?"rgba(44,198,124,"+magnitude+")":"rgba(242,77,86,"+magnitude+")"}}
              onClick={()=>select(m.symbol)}>
              <small>{m.symbol.slice(-2)}</small><span className={x===null||x===0?"":x>0?"positive":"negative"}>{val}</span>
            </button>;
          })}</div>
          <span>{s.advances}/{s.observed}</span><Move x={s.contribution} bp/>
        </div>)}
      </div>
      <p>Choose a member to inspect the underlying trades. Sector impact uses the original index weights.</p>
    </section>
    <Detail item={item} row={picked}/>
  </div>;
}

function More({item}:{item:Experiment}){
  const r=item.result;
  return <details className="mn-b-more"><summary>Sector statistics, minute history and method</summary>
    <table aria-label="Sector comparisons">
      <thead><tr><th>Sector</th><th>Weight</th><th>Covered</th><th>A/D</th><th>Equal</th><th>Weighted</th>
        <th>Above VWAP</th><th>Above mean</th><th>High / low</th><th>Rel. volume</th><th>Dispersion · equal / cap</th></tr></thead>
      <tbody>{[r.total,...r.sectors].map(s=><tr key={s.name}>
        <td>{title(s.name)}</td><td>{pct(s.weight)}</td><td>{pct(s.covered)}</td><td>{format(s.ratio)}</td>
        <td><Move x={s.equal_return}/></td><td><Move x={s.weighted_return}/></td>
        <td>{pct(s.above_vwap)}</td><td>{pct(s.above_mean)}</td><td>{s.highs===null?"—":s.highs+" / "+s.lows}</td>
        <td>{s.relative_volume===null?"—":format(s.relative_volume)+"×"}</td>
        <td>{pct(s.dispersion,3)} / {pct(s.weighted_dispersion,3)}</td>
      </tr>)}</tbody>
    </table>
    <table aria-label="Participation by minute">
      <thead><tr><th>Through UTC</th><th>Advances</th><th>Declines</th><th>Unchanged</th><th>Weight observed</th><th>Covered impact</th></tr></thead>
      <tbody>{r.history.map(h=><tr key={h.end}><td>{clock(h.end)}</td><td>{h.advances}</td><td>{h.declines}</td>
        <td>{h.unchanged}</td><td>{pct(h.covered)}</td><td><Move x={h.contribution} bp/></td></tr>)}</tbody>
    </table>
    <p>The fictional members share an opening free float portfolio. No rebalance occurs. Cash distributions of {pct(r.cash_yield,4)} are excluded from the price return.
      Top eight weight {pct(r.top_eight_weight)} · sum of squared weights {format(r.weight_hhi,5)}.
      Gross share uses absolute contributions. Net breadth subtracts declining from advancing shares by count or weight.</p>
    <p>Volume compares two consecutive five-minute windows. VWAP uses simulated trade quantities. The mean uses five minute closes.
      High and low compare the final price with the prior window’s trades. Missing data suppress full estimates. A/D is unavailable with no declines.</p>
  </details>;
}

export function BreadthLab({anchor,restore,close}:{anchor:Snapshot;restore?:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [index,choose]=useState(0);
  const [task,setTask]=useState<{target:string|boolean}>({target:restore??false});
  const [{saved,error},update]=useState<{saved?:Breadth;error?:string}>({});
  function load(target:string|boolean){
    update({});
    setTask({target});
  }
  useEffect(()=>{
    const modal=dialog.current!;
    modal.showModal();
    return ()=>modal.close();
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    let active=true;
    const timeout=setTimeout(()=>controller.abort(),30000);
    fetchBreadth(anchor,task.target,controller.signal).then(result=>{
      if(!active)return;
      const url=new URL(window.location.href);
      url.searchParams.set("breadth",result.id);
      window.history.replaceState(window.history.state,"",url);
      update({saved:result});
    }).catch(e=>{
      if(active)update({error:e instanceof Error && e.name==="Error"?e.message:"Unavailable or inconsistent breadth study."});
    }).finally(()=>clearTimeout(timeout));
    return ()=>{active=false;controller.abort();clearTimeout(timeout);};
  },[anchor,task]);
  const item=saved?.body.cases[index],r=item?.result;
  return <dialog ref={dialog} className="mn-log mn-breadth" aria-labelledby="mn-b-title"
    onCancel={e=>{e.preventDefault();close();}}>
    <div className="mn-log-title">
      <h2 id="mn-b-title">Market breadth</h2>
      <span>Hypothetical members · No signal · Execution disabled</span>
      <button onClick={close} aria-label="Close breadth"><X size={16}/></button>
    </div>
    {error?<p role="alert">{error} <button onClick={()=>load(task.target)}>Retry breadth</button>
      <button onClick={()=>load(false)}>Rebuild from snapshot</button></p>:
    saved&&item&&r?<>
      <div className="mn-b-action">
        <b>Same index move · {clock(r.start)}–{clock(r.end)} UTC</b>
        <span>{format(item.inputs.index_start)} → {format(item.inputs.index_end)}</span>
        <label><input type="checkbox" checked={saved.body.request.late} onChange={e=>load(e.target.checked)}/> Delay SIM-01 close</label>
        <a download href={breadthExport(saved.id)}><Download size={14}/> Export both cases</a>
      </div>
      <div className="mn-b-cases">{saved.body.cases.map((c,i)=>
        <Summary key={c.shape} item={c} selected={i===index} onClick={()=>choose(i)}/>)}</div>
      <Matrix item={item}/>
      <div className="mn-b-metrics mn-b-check" role="status">
        <span>Index move<b><Move x={r.index_return} bp/></b></span>
        <span>Covered contribution<b><Move x={r.total.contribution} bp/></b></span>
        <span>Residual<b><Move x={r.residual} bp/></b></span>
        <span>Missing weight<b>{pct(r.unobserved_weight)}</b></span>
        <p>{r.unobserved_weight?"Unexplained move includes missing weight. No redistribution.":"All 50 members covered. Residual excludes cash dividends."}</p>
      </div>
      <More item={item}/>
    </>:<p role="status">Verifying member clocks and weights…</p>}
  </dialog>;
}
