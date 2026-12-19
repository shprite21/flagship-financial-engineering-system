"use client";

import {useEffect, useRef, useState} from "react";
import {Download, X} from "lucide-react";
import type {Snapshot} from "@/lib/monument";
import type {Frame} from "@/lib/monument-tape";
import {decisionExport, fetchDecision, type Decision, type Receipt} from "@/lib/monument-decisions";

const format=new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:2});
const money=(n:number|null)=>n===null?"—":format.format(n);
const pnl=(n:number|null)=><span data-pnl={n===null||n===0?"flat":n>0?"gain":"loss"}>{money(n)}</span>;
const time=(s:string)=>new Date(s).toISOString().slice(11,23);
const choice=(c:string)=>c==="ABSTAIN"?"No trade":c;
const statuses={blocked_at_issue:"Blocked at issue",no_entry:"No eligible ask",unpriced_exit:"No exit bid",matured:"Quote-priced"};
const shocks=["−2σ · −1.5","−1σ · 0","0σ · −0.5","0σ · +0.5","+1σ · 0","+2σ · +1.5"];

function stamp(q:Receipt|null){
  return q?<small>#{q.sequence} · {time(q.event)} → {time(q.received)}</small>:"—";
}
function gate(i:Decision["issue"],index:number){
  const leg=i.legs[index], inst=i.terms.legs[index].instrument;
  if(leg.reasons.length)return leg.reasons.map(r=>r==="warmup"?"Needs 21 closes":r.replaceAll("_"," ")).join(" · ");
  if(!leg.quote||leg.mean_inr===null||leg.worst_inr===null)return "Unavailable";
  const reasons=[];
  if(leg.mean_inr<=0)reasons.push("Mean ≤ 0");
  if(leg.worst_inr<-.25*leg.quote.ask*inst.lot*inst.multiplier)reasons.push("Loss > 25% of premium");
  return reasons.join(" · ")||"Eligible";
}
function Outcome({review:r}:{review:NonNullable<Decision["review"]>}){
  return <>
    <div className="mn-b-name"><strong>Quote-side outcome</strong>Through {time(r.through)} UTC
      <em>First eligible ask → first eligible bid</em></div>
    <table aria-label="Quote-side outcome">
      <thead><tr><th>Leg</th><th>Status</th><th>Entry ask</th><th>Exit bid</th><th>Midpoint P&amp;L</th>
        <th>Net P&amp;L</th><th>Stressed P&amp;L</th><th>Loss floor</th></tr></thead>
      <tbody>{r.outcomes.map(row=><tr key={row.side}><th scope="row">{row.side}</th><td>{statuses[row.status]}</td>
        <td>{money(row.entry?.ask??null)}{row.entry&&stamp(row.entry)}</td>
        <td>{money(row.exit?.bid??null)}{row.exit&&stamp(row.exit)}</td>
        <td>{pnl(row.midpoint_pnl_inr)}</td><td>{pnl(row.net_inr)}</td><td>{pnl(row.stressed_inr)}</td>
        <td>{pnl(row.conservative_floor_inr)}</td></tr>)}</tbody>
    </table>
    <div className="mn-b-metrics mn-b-check">
      <span>Scenario rule · {choice(r.issue.illustrative_choice)}<b>{pnl(r.selected_net_inr)}</b></span>
      <span>Spot drift · {choice(r.issue.spot_only)}<b>{pnl(r.spot_only_net_inr)}</b></span>
      <span>No trade<b>{pnl(r.no_trade_net_inr)}</b></span>
      <p>Midpoint excludes costs. Missing exit bids leave net P&amp;L unknown. The loss floor assumes zero recovery.</p>
    </div>
  </>;
}

export function DecisionReplay({frame,anchor,restore,close}:{
  frame:Frame;anchor:Snapshot;restore:string;close:()=>void;
}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [result,setResult]=useState<Decision>();
  const [request,send]=useState<{id?:string;frozen?:Decision}>({id:restore});
  const [busy,working]=useState(true);
  const [problem,fail]=useState("");
  useEffect(()=>{
    const modal=dialog.current!;
    modal.showModal();
    return ()=>modal.close();
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort("timeout"),30_000);
    const task=request.frozen?{frozen:request.frozen}:request.id?{id:request.id}:null;
    fetchDecision(frame,anchor,task,controller.signal).then(data=>{
      if(controller.signal.aborted)return;
      const url=new URL(window.location.href);
      url.searchParams.set("decision",data.id);
      window.history.replaceState(window.history.state,"",url);
      setResult(data);
    }).catch(()=>{
      if(!controller.signal.aborted||controller.signal.reason==="timeout")
        fail(request.frozen?"Couldn’t verify this outcome. The original decision is unchanged.":
          "Couldn’t verify the decision against this chart.");
    }).finally(()=>{
      clearTimeout(timeout);
      if(!controller.signal.aborted||controller.signal.reason==="timeout")working(false);
    });
    return ()=>{clearTimeout(timeout);controller.abort();};
  },[frame,anchor,request]);

  function run(next:typeof request){
    working(true);
    fail("");
    send({...next});
  }
  const issue=result?.issue, review=result?.review;
  return <dialog ref={dialog} className="mn-log mn-breadth mn-c mn-decision" aria-labelledby="mn-decision-title"
    onCancel={e=>{e.preventDefault();e.stopPropagation();close();}}>
    <div className="mn-log-title"><h2 id="mn-decision-title">CE / PE decision replay</h2>
      <span>Synthetic quotes · NO SIGNAL · Execution disabled</span>
      {result&&<a href={decisionExport(result.id)} download><Download size={15}/> Export decision evidence</a>}
      <button aria-label="Close decision replay" onClick={close}><X size={16}/></button></div>
    {problem&&<p role="alert">{problem} <button onClick={()=>run(request)}>Retry</button>
      {request.id&&<button onClick={()=>run({})}>Freeze current chart</button>}</p>}
    {busy&&!issue&&<p role="status">Checking the frozen decision…</p>}
    {issue&&result&&<>
      <div className="mn-b-metrics mn-b-check">
        <span>NIFTY · {anchor.chain.cycle}<b>{issue.terms.legs[0].instrument.strike.toLocaleString("en-IN")}</b></span>
        <span>Frozen · minute {issue.minute}<b>{time(issue.cutoff)} UTC</b></span>
        <span>15 min target<b>{time(issue.horizon)} UTC</b></span>
        <span>Scenario rule<b>{choice(issue.illustrative_choice)}</b></span>
        <span>Spot drift<b>{choice(issue.spot_only)}</b></span>
      </div>
      <table aria-label="Frozen CE PE candidates">
        <thead><tr><th>One lot</th><th>Issue bid / ask</th><th>Sequence · event → receipt UTC</th>
          <th>Scenario mean</th><th>Worst scenario</th><th>Eligibility</th></tr></thead>
        <tbody>{issue.legs.map((leg,j)=><tr key={leg.side}>
          <th scope="row">{leg.side} · {issue.terms.legs[j].instrument.lot} units</th>
          <td>{money(leg.quote?.bid??null)} / {money(leg.quote?.ask??null)}</td><td>{stamp(leg.quote)}</td>
          <td>{pnl(leg.mean_inr)}</td><td>{pnl(leg.worst_inr)}</td><td>{gate(issue,j)}</td>
        </tr>)}</tbody>
      </table>
      <div className="mn-b-name"><strong>Stress scenarios</strong>Spot shock · IV change in percentage points
        <em>Hypothetical P&amp;L · equal weights</em></div>
      <table aria-label="Six stress scenarios">
        <thead><tr><th>Leg</th>{shocks.map(label=><th key={label}>{label}</th>)}</tr></thead>
        <tbody>{issue.legs.map(leg=><tr key={leg.side}><th scope="row">{leg.side}</th>
          {shocks.map((label,k)=><td key={label}>{pnl(leg.scenario_pnl_inr[k]??null)}</td>)}</tr>)}</tbody>
      </table>
      <p>The rule requires a positive mean and limits the worst loss to 25% of the ask premium.
        Costs include {money(issue.fee_paise_per_side/100)} per side plus one adverse tick per side under stress.</p>
      <div className="mn-b-action">
        {!review&&!problem&&<button className="mn-b-open" disabled={busy} onClick={()=>run({frozen:result})}>
          {busy?"Checking future quotes…":"Reveal synthetic outcome"}</button>}
        <span>Each 30-second window starts 250 ms after the close or target. Quotes older than 3 seconds are excluded.</span>
      </div>
      {review&&<Outcome review={review}/>}
      <details><summary>Frozen inputs and evidence IDs</summary>
        <p>Quotes use the anchor spread and implied volatility. Spot shocks use exponentially weighted variance from the last 20 returns.
          The six scenarios have no calibrated probabilities. The drift comparison uses the sign of the average log return.</p>
        {issue.terms.legs.map(t=><p key={t.instrument.side}>{t.instrument.contract} · IV {(100*t.iv).toFixed(3)}%
          {" · "}Tick {money(t.instrument.tick)} · Multiplier {t.instrument.multiplier} · Bid / ask size {t.bid_size} / {t.ask_size}</p>)}
        <p>Issue {review?.issue_id??result.id} · Source {issue.source}</p>
        {review&&<p>Review {result.id} · <a href={decisionExport(review.issue_id)} download>Export original issue</a></p>}
        <p>Chart {frame.id} · Snapshot {anchor.id}</p>
      </details>
    </>}
  </dialog>;
}
