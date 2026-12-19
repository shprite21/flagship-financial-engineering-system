"use client";

import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { z } from "zod";
import type { Frame } from "@/lib/monument-tape";

const base="/integrations/engine/api/research/monument/candidate-rank";
const hash=z.string().regex(/^[a-f0-9]{64}$/);
const contract=z.string().regex(/^[A-Z0-9._:-]{1,72}$/);
const instant=z.string().datetime({offset:true});
const side=z.enum(["CE","PE"]);
const cycle=z.enum(["weekly","monthly"]);
const positive=z.number().finite().positive();
const amount=z.number().finite().nullable();

const pair=z.object({cycle,strike:positive,expiry:instant,contracts:z.tuple([contract,contract])});
const candidate=z.object({
  cycle,contract,side,strike:positive,expiry:instant,reasons:z.array(z.string()),
  entry_proxy_inr:positive.nullable(),mean_stressed_inr:amount,worst_stressed_inr:amount,
  mean_fraction_of_cost:amount,worst_fraction_of_cost:amount,illustrative_rank:z.number().int().min(1).max(12).nullable(),
});
const book=z.object({
  classification:z.literal("synthetic-quote-replay"),execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),
  source:hash,minute:z.number().int().min(1).max(44),cutoff:instant,horizon:instant,anchors:z.tuple([hash,hash]),
  strike_reference_spot:positive,strike_reference:z.enum(["last_closed_spot","initial_spot_grid_only"]),
  pairs:z.array(pair).min(1).max(6),candidates:z.array(candidate).min(2).max(12),selected_contract:contract.nullable(),
});
const outcome=z.object({side,status:z.enum(["blocked_at_issue","no_entry","unpriced_exit","matured"]),net_inr:amount});
const pairReview=z.object({outcomes:z.tuple([outcome,outcome])}).nullable();
const schema=z.object({
  id:hash,book,review:z.object({issue_id:hash,book,pairs:z.array(pairReview).min(1).max(6),
    selected_net_inr:amount,no_trade_net_inr:z.literal(0)}).nullable(),
});
type Ranking=z.infer<typeof schema>;
type Outcome=z.infer<typeof outcome>;
type Task={mode:"freeze"}|{mode:"restore";id:string}|{mode:"review";frozen:Ranking};
const rankQuery="candidateRank";

function validate(raw:unknown,frame:Frame,task:Task){
  const value=schema.parse(raw);
  const {id,book:b,review}=value;
  const cutoff=Date.parse(b.cutoff),horizon=Date.parse(b.horizon);
  if(b.minute!==frame.minute||cutoff!==Date.parse(frame.cutoff)||horizon-cutoff!==15*60_000||
    !b.anchors.includes(frame.request.anchor)||b.anchors[0]===b.anchors[1]||
    b.candidates.length!==2*b.pairs.length||new Set(b.candidates.map(c=>c.contract)).size!==b.candidates.length||
    (task.mode==="restore"&&id!==task.id)||(task.mode==="freeze"&&review)||
    (task.mode==="review"&&(review?.issue_id!==task.frozen.id||id===task.frozen.id||
      JSON.stringify(b)!==JSON.stringify(task.frozen.book))))throw Error("Ranking does not match this frozen chart.");
  let selected:Outcome|undefined;
  if(review&&(review.issue_id===id||review.pairs.length!==b.pairs.length||
    JSON.stringify(review.book)!==JSON.stringify(b)))throw Error("Ranked review does not match the frozen book.");
  for(const [i,p] of b.pairs.entries()){
    const outcomePair=review?.pairs[i]?.outcomes;
    for(const [j,leg] of (["CE","PE"] as const).entries()){
      const row=b.candidates[2*i+j],o=outcomePair?.[j];
      const values=[row.entry_proxy_inr,row.mean_stressed_inr,row.worst_stressed_inr,
        row.mean_fraction_of_cost,row.worst_fraction_of_cost];
      if(row.contract!==p.contracts[j]||row.side!==leg||row.cycle!==p.cycle||
        row.strike!==p.strike||row.expiry!==p.expiry||
        (row.illustrative_rank!==null&&Date.parse(row.expiry)<=horizon)||
        (row.illustrative_rank!==null)!==(row.reasons.length===0)||
        !(values.every(x=>x===null)||values.every(x=>x!==null))||
        (row.illustrative_rank!==null&&(row.mean_stressed_inr===null||row.mean_stressed_inr<=0))||
        (o&&(o.side!==leg||(o.net_inr!==null)!==(o.status==="matured"))))
        throw Error("Contract or outcome evidence is inconsistent.");
      if(row.contract===b.selected_contract)selected=o;
    }
  }
  const ranked=b.candidates.filter(c=>c.illustrative_rank!==null)
    .sort((a,c)=>a.illustrative_rank!-c.illustrative_rank!);
  if(ranked.some((c,i)=>c.illustrative_rank!==i+1)||(ranked[0]?.contract??null)!==b.selected_contract||
    (review&&review.selected_net_inr!==(b.selected_contract===null||selected?.status==="no_entry"?0:selected?.net_inr??null)))
    throw Error("Ranking or no-trade comparator is inconsistent.");
  return value;
}

async function request(frame:Frame,task:Task,signal:AbortSignal) {
  const id=task.mode==="restore"?hash.parse(task.id):task.mode==="review"?hash.parse(task.frozen.id):"";
  const url=base+(id?"/"+id:"")+(task.mode==="review"?"/review":"");
  const body=task.mode==="freeze"?{tape:frame.id,minute:frame.minute}:task.mode==="review"?{tape:frame.id}:undefined;
  const response=await fetch(url,{signal,cache:"no-store",...(body?
    {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{})});
  if(!response.ok)throw Error("Ranked alternatives are unavailable in this replay.");
  return validate(await response.json(),frame,task);
}

const cashFormat=new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:2});
const money=(n:number|null)=>n===null?"—":cashFormat.format(n);
const clock=(s:string)=>s.slice(11,19)+" UTC";
const percent=(n:number|null)=>n===null?"":(n*100).toFixed(2)+"% of cost";
const signed=(n:number|null)=>n===null||n===0?undefined:n>0?"up":"down";
const reasonLabel=(s:string)=>s.replaceAll("_"," ").replace(/:(?=\S)/g,": ");
function outcomeLabel(o:Outcome|null|undefined){
  if(!o)return "Unavailable";
  if(o.status==="matured")return money(o.net_inr);
  if(o.status==="no_entry")return "No eligible entry ask";
  return o.status==="unpriced_exit"?"Unpriced exit":"Blocked at issue";
}

function EvidenceTable({result}:{result:Ranking}){
  const b=result.book, review=result.review;
  const byContract=new Map<string,Outcome>();
  const rows=[...b.candidates].sort((a,c)=>(a.illustrative_rank??13)-(c.illustrative_rank??13));
  review?.pairs.forEach((p,i)=>p?.outcomes.forEach((o,j)=>byContract.set(b.pairs[i].contracts[j],o)));
  return <>
    <p>Frozen {clock(b.cutoff)} · 15-minute review target {clock(b.horizon)}. Three nearest strikes per
      synthetic expiry; spot reference {b.strike_reference_spot.toLocaleString("en-IN",{maximumFractionDigits:2})}
      {" "}({b.strike_reference==="last_closed_spot"?"last closed spot":"initial grid only, not observed spot"}).</p>
    <p>Illustrative result: <b>{b.selected_contract??"No trade"}</b>. The cost proxy includes the reference ask,
      round-trip fee and adverse tick stress. Worst scenario is the lowest of six shocks, not a stop or maximum loss.
      Declined candidates stay visible.</p>
    <div className="mn-decision-scroll"><table className="mn-rank-table" aria-label="Ranked CE PE alternatives">
      <thead><tr><th scope="col">Rank</th><th scope="col">Alternative</th><th scope="col">Expiry (UTC)</th>
        <th scope="col">Stressed cost proxy</th><th scope="col">Mean stressed P&amp;L</th>
        <th scope="col">Worst scenario P&amp;L</th><th scope="col">Eligibility</th>
        {review&&<th scope="col">Quote-side result</th>}</tr></thead>
      <tbody>
        <tr data-alternative="no-trade" data-selected={b.selected_contract===null}>
          <td>—</td><th scope="row">No trade <small>Baseline</small></th><td>—</td>
          <td>{money(0)}</td><td>{money(0)}</td><td>{money(0)}</td><td>Always available</td>
          {review&&<td>{money(review.no_trade_net_inr)}</td>}
        </tr>
        {rows.map(c=>{
          const o=byContract.get(c.contract);
          return <tr key={c.contract} data-alternative={c.contract} data-rank={c.illustrative_rank??undefined}
            data-selected={b.selected_contract===c.contract}>
            <td>{c.illustrative_rank??"—"}</td>
            <th scope="row">{c.strike.toLocaleString("en-IN")} {c.side} <small>{c.contract}</small></th>
            <td><time dateTime={c.expiry}>{c.expiry.slice(0,10)}</time><small>{c.cycle}</small></td>
            <td>{money(c.entry_proxy_inr)}</td>
            <td data-pnl={signed(c.mean_stressed_inr)}>{money(c.mean_stressed_inr)}<small>{percent(c.mean_fraction_of_cost)}</small></td>
            <td data-pnl={signed(c.worst_stressed_inr)}>{money(c.worst_stressed_inr)}<small>{percent(c.worst_fraction_of_cost)}</small></td>
            <td>{c.reasons.length?<><b>Rejected</b><small>{c.reasons.map(reasonLabel).join("; ")}</small></>:
              "Passed synthetic checks"}</td>
            {review&&<td data-pnl={signed(o?.net_inr??null)}>{outcomeLabel(o)}</td>}
          </tr>;
        })}
      </tbody>
    </table></div>
    {review&&<p>Illustrative choice outcome: <b>{review.selected_net_inr===null?"Unpriced":money(review.selected_net_inr)}</b>.
      The quote-side review prices each alternative separately. It is not a fill, broker order or simultaneous portfolio.</p>}
    <details className="mn-rank-proof">
      <summary>Replay evidence</summary>
      <p>Frozen book <code>{review?.issue_id??result.id}</code></p>
      {review&&<p>Revealed review <code>{result.id}</code></p>}
      <p>Synchronized expiry snapshots <code>{b.anchors[0]}</code> · <code>{b.anchors[1]}</code></p>
      <p>Calculation source <code>{b.source}</code></p>
    </details>
  </>;
}

export function RankedCandidates({frame,restore}:{frame:Frame;restore:string|null}){
  const [task,run]=useState<Task>(()=>restore?{mode:"restore",id:restore}:{mode:"freeze"});
  const [retry,retryWithSameInput]=useState(0);
  const [result,show]=useState<Ranking>();
  const [problem,fail]=useState("");
  const [busy,loading]=useState(true);
  useEffect(()=>{
    let current=true;
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),45000);
    const animation=requestAnimationFrame(()=>request(frame,task,controller.signal).then(value=>{
      if(!current)return;
      const url=new URL(window.location.href);
      url.searchParams.set(rankQuery,value.id);
      window.history.replaceState(window.history.state,"",url);
      show(value);
    }).catch(()=>{
      if(current)fail(task.mode==="review"?"Couldn’t reveal the ranked quote outcomes.":"Couldn’t open ranked alternatives.");
    }).finally(()=>{
      clearTimeout(timer);
      if(current)loading(false);
    }));
    return ()=>{current=false;cancelAnimationFrame(animation);clearTimeout(timer);controller.abort();};
  },[frame,task,retry]);
  function start(next:Task){
    fail("");loading(true);run(next);
  }
  return <section id="mn-ranked-alternatives" className="mn-decision-evidence mn-rank"
    aria-labelledby="mn-rank-title" aria-busy={busy}>
    <h3 id="mn-rank-title">Ranked alternatives</h3>
    <p>Synthetic research only · NO SIGNAL · Execution disabled</p>
    {busy&&!result&&<p role="status">Freezing the strike and expiry comparison…</p>}
    {problem&&<div role="alert">{problem} <button onClick={()=>{
      fail("");loading(true);retryWithSameInput(x=>x+1);
    }}>Retry ranked evidence</button>
      {task.mode==="restore"&&<button onClick={()=>start({mode:"freeze"})}>Rebuild ranking from chart</button>}</div>}
    {result&&<>
      <EvidenceTable result={result}/>
      <div className="mn-rank-actions">
        <a download href={base+"/"+result.id+"/export"}><Download aria-hidden="true" size={14}/> Export ranked evidence</a>
        {!result.review&&<button disabled={busy} onClick={()=>start({mode:"review",frozen:result})}>
          {busy?"Reviewing ranked quotes…":"Reveal ranked quote outcomes"}
        </button>}
      </div>
    </>}
  </section>;
}
