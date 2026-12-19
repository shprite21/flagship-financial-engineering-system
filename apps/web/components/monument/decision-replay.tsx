"use client";

import { useEffect, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { z } from "zod";
import type { Frame } from "@/lib/monument-tape";

const base="/integrations/engine/api/research/monument/decisions";
const hash=z.string().regex(/^[0-9a-f]{64}$/);
const side=z.enum(["CE","PE"]);
const choice=z.enum(["CE","PE","ABSTAIN"]);
const instant=z.string().datetime({offset:true});
const amount=z.number().finite().nullable();
const quote=z.object({bid:z.number().positive().nullable(),ask:z.number().positive().nullable(),
  event:instant,received:instant,bid_size:z.number().int().nonnegative().nullable(),
  ask_size:z.number().int().nonnegative().nullable()});
const candidate=z.object({side,quote:quote.nullable(),reasons:z.array(z.string()),
  mean_inr:amount,worst_inr:amount});
const outcome=z.object({side,status:z.enum(["blocked_at_issue","no_entry","unpriced_exit","matured"]),
  entry:quote.nullable(),exit:quote.nullable(),midpoint_pnl_inr:amount,net_inr:amount,
  stressed_inr:amount,conservative_floor_inr:amount});
const record=z.object({id:hash,issue:z.object({
  classification:z.literal("synthetic-quote-replay"),execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),
  cutoff:instant,horizon:instant,minute:z.number().int().min(1).max(44),
  terms:z.object({legs:z.tuple([
    z.object({instrument:z.object({contract:z.string(),side:z.literal("CE"),lot:z.number().int().positive()})}),
    z.object({instrument:z.object({contract:z.string(),side:z.literal("PE"),lot:z.number().int().positive()})}),
  ])}),
  legs:z.tuple([candidate,candidate]),illustrative_choice:choice,spot_only:choice,
  fee_paise_per_side:z.number().int().nonnegative(),stress_ticks_per_side:z.number().int().positive(),
}),review:z.object({
  issue_id:hash,through:instant,outcomes:z.tuple([outcome,outcome]),
  selected_net_inr:amount,spot_only_net_inr:amount,no_trade_net_inr:z.literal(0),
}).nullable()});
type Result=z.infer<typeof record>;

const money=(value:number|null)=>value===null?"—":new Intl.NumberFormat("en-IN",{
  style:"currency",currency:"INR",maximumFractionDigits:2,
}).format(value);
const time=(s:string)=>new Date(s).toLocaleTimeString("en-GB",{timeZone:"UTC"})+" UTC";
const outcomeLabels={blocked_at_issue:"Blocked at issue",no_entry:"No eligible ask",unpriced_exit:"No eligible exit bid",matured:"Quote-priced"};
const describe=(s:string)=>s.replaceAll("_"," ");
const choiceLabel=(c:z.infer<typeof choice>)=>c==="ABSTAIN"?"No trade":c;

async function read(frame:Frame,id:string,signal:AbortSignal,reveal=false){
  if(id)hash.parse(id);
  const url=base+(id?"/"+id:"")+(reveal?"/reviews":"");
  const body=reveal?{tape:frame.id}:id?undefined:{tape:frame.id,minute:frame.minute};
  const response=await fetch(url,{signal,cache:"no-store",...(body?
    {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{})});
  if(!response.ok)throw Error("Decision replay unavailable in this profile.");
  const value=record.parse(await response.json());
  const {issue,review}=value;
  if ((!reveal&&id&&id!==value.id)||(reveal&&review?.issue_id!==id)||(!id&&review)||
      issue.minute!==frame.minute||Date.parse(issue.cutoff)!==Date.parse(frame.cutoff)||
      Date.parse(issue.horizon)-Date.parse(issue.cutoff)!==15*60_000||
      issue.terms.legs[0].instrument.contract!==frame.model.call||
      issue.terms.legs[1].instrument.contract!==frame.model.put||
      issue.legs[0].side!=="CE"||issue.legs[1].side!=="PE"||
      (review&&(review.outcomes[0].side!=="CE"||review.outcomes[1].side!=="PE"||
        Date.parse(review.through)<=Date.parse(issue.horizon))))throw Error("The decision does not match this chart.");
  return value;
}

export function DecisionReplay({frame,restore,close}:{frame:Frame;restore:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [result,setResult]=useState<Result>();
  const [attempt,retry]=useState(0);
  const [busy,working]=useState(true);
  const [problem,fail]=useState("");
  const active=useRef<AbortController|null>(null);
  useEffect(()=>{
    const modal=dialog.current!;
    modal.showModal();
    return ()=>{modal.close();active.current?.abort();};
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    active.current=controller;
    const timeout=setTimeout(()=>controller.abort("timeout"),30_000);
    read(frame,restore,controller.signal).then(data=>{
      if(controller.signal.aborted)return;
      setResult(data);
      const url=new URL(window.location.href);
      url.searchParams.set("decision",data.id);
      window.history.replaceState(window.history.state,"",url);
    }).catch(()=>{
      if(!controller.signal.aborted||controller.signal.reason==="timeout")
        fail("Can’t load the decision. Retry, or reopen from the current chart.");
    }).finally(()=>{
      clearTimeout(timeout);
      if(!controller.signal.aborted||controller.signal.reason==="timeout")working(false);
    });
    return ()=>{clearTimeout(timeout);controller.abort();};
  },[frame,restore,attempt]);

  async function reveal(){
    if(!result||result.review||busy)return;
    const controller=new AbortController();
    active.current=controller;
    const timeout=setTimeout(()=>controller.abort("timeout"),30_000);
    working(true);fail("");
    try{
      const data=await read(frame,result.id,controller.signal,true);
      if(controller.signal.aborted)return;
      setResult(data);
      const url=new URL(window.location.href);
      url.searchParams.set("decision",data.id);
      window.history.replaceState(window.history.state,"",url);
    }catch{
      if(!controller.signal.aborted||controller.signal.reason==="timeout")fail("Couldn’t reveal the synthetic outcome. Retry.");
    }finally{
      clearTimeout(timeout);
      if(!controller.signal.aborted||controller.signal.reason==="timeout")working(false);
    }
  }
  const issue=result?.issue, review=result?.review;
  return <dialog ref={dialog} className="mn-log mn-breadth" aria-labelledby="mn-decision-title"
    onCancel={e=>{e.preventDefault();e.stopPropagation();close();}}>
    <div className="mn-log-title"><h2 id="mn-decision-title">CE / PE decision replay</h2>
      <span>Synthetic quote proxy · NO SIGNAL · Execution disabled</span>
      {result&&<a href={base+"/"+result.id+"/export"} download><Download size={15}/> Export decision evidence</a>}
      <button aria-label="Close decision replay" onClick={close}><X size={16}/></button></div>
    {problem&&<p role="alert">{problem} {!issue&&<button onClick={()=>{working(true);fail("");retry(attempt+1);}}>Retry</button>}</p>}
    {busy&&!issue&&<p role="status">Freezing the decision at the current virtual close…</p>}
    {issue&&<>
      <p>Frozen {time(issue.cutoff)} · 15-minute exit target {time(issue.horizon)}.
        One lot per leg; illustrative {money(issue.fee_paise_per_side/100)} per side and {issue.stress_ticks_per_side} adverse tick per side in stress.</p>
      <p>Illustrative scenario choice: <b>{choiceLabel(issue.illustrative_choice)}</b>.
        Spot-only comparator: <b>{choiceLabel(issue.spot_only)}</b>. No trade is always available.</p>
      <div style={{overflowX:"auto"}}><table aria-label="Frozen CE PE candidates">
        <thead><tr><th>Leg</th><th>Issue bid / ask</th><th>Scenario mean</th><th>Worst scenario</th><th>Eligibility</th></tr></thead>
        <tbody>{issue.legs.map((leg,i)=><tr key={leg.side}><th scope="row">{leg.side} · {issue.terms.legs[i].instrument.lot} units</th>
          <td>{money(leg.quote?.bid??null)} / {money(leg.quote?.ask??null)}</td><td>{money(leg.mean_inr)}</td>
          <td>{money(leg.worst_inr)}</td><td>{leg.reasons.length?leg.reasons.map(describe).join(", "):"Synthetic checks passed"}</td></tr>)}</tbody>
      </table></div>
      <p>Scenario means and worst cases summarize six hypothetical spot and volatility shocks. They are not calibrated odds or orders.</p>
      {!review&&<button disabled={busy} onClick={reveal}>{busy?"Reviewing future synthetic quotes…":"Reveal synthetic outcome"}</button>}
      {review&&<>
        <h3>Outcome through {time(review.through)}</h3>
        <div style={{overflowX:"auto"}}><table aria-label="Quote-side outcome">
          <thead><tr><th>Leg</th><th>Status</th><th>Entry ask</th><th>Exit bid</th><th>Midpoint P&amp;L</th><th>Net</th><th>Stress / loss bound</th></tr></thead>
          <tbody>{review.outcomes.map(row=><tr key={row.side}><th scope="row">{row.side}</th><td>{outcomeLabels[row.status]}</td>
            <td>{money(row.entry?.ask??null)}</td><td>{money(row.exit?.bid??null)}</td><td>{money(row.midpoint_pnl_inr)}</td>
            <td>{money(row.net_inr)}</td><td>{money(row.stressed_inr??row.conservative_floor_inr)}</td></tr>)}</tbody>
        </table></div>
        <p>Illustrative choice {money(review.selected_net_inr)} · Spot-only {money(review.spot_only_net_inr)} · No trade {money(review.no_trade_net_inr)}.
          No eligible entry is flat; an unpriced exit stays unknown and may lose the whole premium.</p>
      </>}
    </>}
  </dialog>;
}
