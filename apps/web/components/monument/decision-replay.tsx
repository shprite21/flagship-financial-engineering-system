"use client";

import { useEffect, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { z } from "zod";
import type { Frame } from "@/lib/monument-tape";
import { RankedCandidates } from "./ranked-candidates";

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
type Quote=z.infer<typeof quote>;
type Outcome=z.infer<typeof outcome>;

const money=(value:number|null)=>value===null?"—":new Intl.NumberFormat("en-IN",{
  style:"currency",currency:"INR",maximumFractionDigits:2,
}).format(value);
const time=(s:string)=>new Date(s).toLocaleTimeString("en-GB",{timeZone:"UTC"})+" UTC";
const quoteTime=(s:string)=>new Date(s).toISOString().slice(11,23)+" UTC";
const outcomeLabels={blocked_at_issue:"Blocked at issue",no_entry:"No eligible ask",unpriced_exit:"No eligible exit bid",matured:"Quote-priced"};
const quoteClock=(q:Quote)=>Date.parse(q.event)<=Date.parse(q.received);
function validOutcome(row:Outcome,c:z.infer<typeof candidate>,cutoff:number,horizon:number,through:number){
  if ((row.status==="blocked_at_issue")!==!!c.reasons.length)return false;
  if ((row.entry!==null)!==["matured","unpriced_exit"].includes(row.status)||
      (row.exit!==null)!==(row.status==="matured"))return false;
  const {entry,exit}=row;
  return (!entry||(entry.ask!==null&&quoteClock(entry)&&Date.parse(entry.event)>cutoff&&
      Date.parse(entry.received)<=horizon))&&
    (!exit||(exit.bid!==null&&quoteClock(exit)&&Date.parse(exit.event)>horizon&&Date.parse(exit.received)<=through));
}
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
  const cutoff=Date.parse(issue.cutoff),horizon=Date.parse(issue.horizon);
  if ((!reveal&&id&&id!==value.id)||(reveal&&review?.issue_id!==id)||(!id&&review)||
      issue.minute!==frame.minute||cutoff!==Date.parse(frame.cutoff)||
      horizon-cutoff!==15*60_000||
      issue.terms.legs[0].instrument.contract!==frame.model.call||
      issue.terms.legs[1].instrument.contract!==frame.model.put||
      issue.legs[0].side!=="CE"||issue.legs[1].side!=="PE"||
      issue.legs.some(c=>c.quote&&(!quoteClock(c.quote)||Date.parse(c.quote.received)>cutoff))||
      (review&&(Date.parse(review.through)<=horizon||review.outcomes.some((row,i)=>
        row.side!==issue.legs[i].side||!validOutcome(row,issue.legs[i],cutoff,horizon,Date.parse(review.through))))))
    throw Error("The decision does not match this chart.");
  return value;
}

type MarkerKind="issue"|"entry"|"horizon"|"exit";
const glyph:Record<MarkerKind,string>={issue:"◇",entry:"▲",horizon:"│",exit:"■"};

function Marker({kind,label,clock,quote:q,price}:{kind:MarkerKind;label:string;clock?:string;quote?:Quote;price?:number}){
  return <span className="mn-decision-marker" data-marker={kind}>
    <strong><span aria-hidden="true" className="mn-decision-glyph">{glyph[kind]}</span>{label}</strong>
    {price!==undefined&&<span>{money(price)} per unit</span>}
    {clock&&<time dateTime={clock}>{quoteTime(clock)}</time>}
    {q&&<><span>Event <time dateTime={q.event}>{quoteTime(q.event)}</time></span>
      <span>Received <time dateTime={q.received}>{quoteTime(q.received)}</time></span></>}
  </span>;
}

function DecisionTimeline({issue,review}:{issue:Result["issue"];review:Result["review"]}){
  return <section className="mn-decision-evidence" aria-labelledby="mn-decision-timeline">
    <h3 id="mn-decision-timeline">Decision and quote timeline</h3>
    <p>Milestones are shown in order, not to time scale. The frozen ask is a decision input. Replay quotes are hypothetical pricing evidence, not fills.</p>
    <div className="mn-decision-scroll"><table aria-label="Decision and quote timeline">
      <thead><tr><th scope="col">Leg</th><th scope="col">Frozen decision</th><th scope="col">Replay entry</th>
        <th scope="col">Time invalidation</th><th scope="col">Replay exit</th></tr></thead>
      <tbody>{issue.legs.map((leg,i)=>{
        const row=review?.outcomes[i];
        const rejected=leg.reasons.length>0;
        return <tr key={leg.side}><th scope="row">{leg.side}</th>
          <td><Marker kind="issue" label={rejected?"Blocked at issue":issue.illustrative_choice===leg.side?
            "Illustrative proposal":"Candidate not chosen"} clock={issue.cutoff}/>
            {leg.quote?.ask!=null&&<span className="mn-decision-reference">Reference ask {money(leg.quote.ask)} per unit
              <br/>Received <time dateTime={leg.quote.received}>{quoteTime(leg.quote.received)}</time></span>}</td>
          <td>{row?.entry?.ask!=null?<Marker kind="entry" label="Replay entry ask" quote={row.entry} price={row.entry.ask}/>:
            row?outcomeLabels[row.status]:"Hidden until reveal"}</td>
          <td><Marker kind="horizon" label="15-minute exit target" clock={issue.horizon}/>
            <span className="mn-decision-reference">No price implied</span></td>
          <td>{row?.exit?.bid!=null?<Marker kind="exit" label="Replay exit bid" quote={row.exit} price={row.exit.bid}/>:
            row?row.status==="unpriced_exit"?"Unpriced exit":"No entry to price":"Hidden until reveal"}</td>
        </tr>;
      })}</tbody>
    </table></div>
    <p><b>Stop loss: not modeled.</b> The replay only tests the scheduled exit after the 15-minute target.
      No stop, trailing stop or profit target is inferred from the bars. If no eligible exit bid arrives, the outcome stays unpriced.</p>
  </section>;
}

export function DecisionReplay({frame,restore,close}:{frame:Frame;restore:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [result,setResult]=useState<Result>();
  const [ranking,openRanking]=useState<string|null>(()=>restore?
    new URL(window.location.href).searchParams.get("candidateRank"):null);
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
      <p><button aria-expanded={ranking!==null} aria-controls="mn-ranked-alternatives" onClick={()=>{
        if(ranking===null)openRanking("");
        else{
          const url=new URL(window.location.href);
          url.searchParams.delete("candidateRank");
          url.searchParams.delete("rankedContract");
          window.history.replaceState(window.history.state,"",url);
          openRanking(null);
        }
      }}>{ranking===null?"Compare ranked alternatives":"Hide ranked alternatives"}</button></p>
      {ranking!==null&&<RankedCandidates frame={frame} restore={ranking||null}/>}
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
      <DecisionTimeline issue={issue} review={review??null}/>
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
