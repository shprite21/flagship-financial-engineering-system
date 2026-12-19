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

const count=z.number().int().nonnegative();
const quote=z.object({
  symbol:contract,instrument_version:hash,sequence:count,event:instant,received:instant,
  bid:positive.nullable(),ask:positive.nullable(),bid_size:count.nullable(),ask_size:count.nullable(),
});
const instrument=z.object({
  contract,symbol:contract,side,strike:positive,expiry:instant,last_trade:instant,
  lot:z.number().int().positive(),multiplier:z.number().int().positive(),tick:positive,
});
const issueLeg=z.object({
  side,quote:quote.nullable(),reasons:z.array(z.string()),scenario_pnl_inr:z.array(z.number().finite()).max(6),
});
const pairIssue=z.object({
  classification:z.literal("synthetic-quote-replay"),execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),
  source:hash,minute:z.number().int().min(1).max(44),cutoff:instant,horizon:instant,
  terms:z.object({legs:z.tuple([z.object({instrument}),z.object({instrument})])}),
  legs:z.tuple([issueLeg,issueLeg]),fee_paise_per_side:count,stress_ticks_per_side:z.number().int().positive(),
});
const pair=z.object({
  cycle,strike:positive,expiry:instant,contracts:z.tuple([contract,contract]),
  issue:pairIssue.nullable(),reasons:z.array(z.string()),
});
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
const outcome=z.object({
  side,status:z.enum(["blocked_at_issue","no_entry","unpriced_exit","matured"]),
  entry:quote.nullable(),exit:quote.nullable(),net_inr:amount,midpoint_pnl_inr:amount,stressed_inr:amount,
  conservative_floor_inr:amount,
});
const receiptList=z.array(quote).max(64);
const pairReview=z.object({
  issue_id:hash,issue:pairIssue,through:instant,receipts:z.tuple([receiptList,receiptList]),
  outcomes:z.tuple([outcome,outcome]),
}).nullable();
const schema=z.object({
  id:hash,book,review:z.object({issue_id:hash,book,pairs:z.array(pairReview).min(1).max(6),
    selected_net_inr:amount,no_trade_net_inr:z.literal(0)}).nullable(),
});
type Ranking=z.infer<typeof schema>;
type Outcome=z.infer<typeof outcome>;
type Quote=z.infer<typeof quote>;
type Candidate=z.infer<typeof candidate>;
type Pair=z.infer<typeof pair>;
type PairReview=z.infer<typeof pairReview>;
type Task={mode:"freeze"}|{mode:"restore";id:string}|{mode:"review";frozen:Ranking};
const rankQuery="candidateRank";
const contractQuery="rankedContract";
const qclock=(q:Quote)=>Date.parse(q.event)<=Date.parse(q.received);
const sameQuote=(a:Quote,b:Quote)=>JSON.stringify(a)===JSON.stringify(b);

function validReceiptTrace(o:Outcome,receipts:Quote[],symbol:string,cutoff:number,horizon:number,through:number){
  const {entry,exit,status}=o;
  if ((entry!==null)!==["matured","unpriced_exit"].includes(status)||(exit!==null)!==(status==="matured")||
    (o.midpoint_pnl_inr!==null)!==(status==="matured")||(o.stressed_inr!==null)!==(status==="matured")||
    (o.conservative_floor_inr!==null)!==(status==="unpriced_exit")||
    new Set(receipts.map(q=>q.sequence)).size!==receipts.length||
    new Set(receipts.map(q=>q.instrument_version)).size>1||
    receipts.some(q=>q.symbol!==symbol||!qclock(q)||Date.parse(q.event)<=cutoff||Date.parse(q.received)>through))
    return false;
  return (!entry||(entry.ask!==null&&Date.parse(entry.received)<=horizon&&receipts.some(q=>sameQuote(entry,q))))&&
    (!exit||(exit.bid!==null&&Date.parse(exit.event)>horizon&&receipts.some(q=>sameQuote(exit,q))));
}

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
    const check=review?.pairs[i];
    const local=p.issue;
    if((local&&(local.minute!==b.minute||local.cutoff!==b.cutoff||local.horizon!==b.horizon))||
      (review&&!!check!==!!local)||(check&&(JSON.stringify(check.issue)!==JSON.stringify(local)||
        Date.parse(check.through)<=horizon)))throw Error("Paired quote evidence is inconsistent.");
    for(const [j,leg] of (["CE","PE"] as const).entries()){
      const row=b.candidates[2*i+j],o=check?.outcomes[j];
      const decision=local?.legs[j],terms=local?.terms.legs[j].instrument;
      const q=decision?.quote;
      const values=[row.entry_proxy_inr,row.mean_stressed_inr,row.worst_stressed_inr,
        row.mean_fraction_of_cost,row.worst_fraction_of_cost];
      if(row.contract!==p.contracts[j]||row.side!==leg||row.cycle!==p.cycle||
        row.strike!==p.strike||row.expiry!==p.expiry||
        (row.illustrative_rank!==null&&Date.parse(row.expiry)<=horizon)||
        (row.illustrative_rank!==null)!==(row.reasons.length===0)||
        !(values.every(x=>x===null)||values.every(x=>x!==null))||
        (row.illustrative_rank!==null&&(row.mean_stressed_inr===null||row.mean_stressed_inr<=0||!local))||
        (terms&&(terms.contract!==row.contract||terms.strike!==row.strike||terms.expiry!==row.expiry||
          terms.side!==leg||decision?.side!==leg))||
        (q&&(q.symbol!==terms?.symbol||!qclock(q)||Date.parse(q.received)>cutoff))||
        (check&&o&&(o.side!==leg||(o.net_inr!==null)!==(o.status==="matured")||
          (o.status==="blocked_at_issue")!==!!decision?.reasons.length||
          !terms||!validReceiptTrace(o,check.receipts[j],terms.symbol,cutoff,horizon,Date.parse(check.through)))))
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

const quoteClock=(s:string)=>new Date(s).toISOString().slice(11,23)+" UTC";

function QuoteTimes({q}:{q:Quote}){
  return <><time dateTime={q.event}>{quoteClock(q.event)}</time>
    <small>Received <time dateTime={q.received}>{quoteClock(q.received)}</time></small></>;
}

function ContractInspector({row,pair,leg,review,reviewed,close}:{
  row:Candidate;pair:Pair;leg:0|1;review:PairReview|undefined;reviewed:boolean;close:()=>void;
}){
  const issue=pair.issue, reference=issue?.legs[leg].quote;
  const scenarios=issue?.legs[leg].scenario_pnl_inr??[];
  const terms=issue?.terms.legs[leg].instrument;
  const o=review?.outcomes[leg];
  const receipts=[...(review?.receipts[leg]??[])].sort((a,b)=>Date.parse(a.received)-Date.parse(b.received)||a.sequence-b.sequence);
  function useOf(q:Quote){
    if(q.sequence===o?.entry?.sequence)return "Entry ask used for pricing";
    if(q.sequence===o?.exit?.sequence)return "Exit bid used for pricing";
    return "Observed only";
  }
  return <section id="mn-ranked-contract-quote" className="mn-rank-inspect" aria-labelledby="mn-ranked-contract-title">
    <div className="mn-rank-inspect-title">
      <h4 id="mn-ranked-contract-title">Contract quote evidence</h4>
      <button aria-label="Close contract quote evidence" onClick={close}>Close</button>
    </div>
    <p><b>{row.contract}</b> · {row.strike.toLocaleString("en-IN")} {row.side} · {row.cycle} ·
      expires <time dateTime={row.expiry}>{row.expiry.slice(0,10)} {clock(row.expiry)}</time></p>
    {terms&&<p>One lot: {terms.lot} units · Cash multiplier: {terms.multiplier} · Tick: {money(terms.tick)} ·
      last trade <time dateTime={terms.last_trade}>{terms.last_trade.slice(0,10)} {clock(terms.last_trade)}</time></p>}
    <p>{row.reasons.length?<><b>Rejected by ranking.</b> {row.reasons.map(reasonLabel).join("; ")}.</>:
      "Passed synthetic ranking checks. This is not an actionable signal."}</p>
    <div className="mn-rank-inspect-grid">
      <section aria-label="Frozen quote input">
        <h5>Frozen quote input</h5>
        {issue&&<p>Decision cutoff <time dateTime={issue.cutoff}>{quoteClock(issue.cutoff)}</time></p>}
        {reference?<dl>
          <div><dt>Reference bid / ask</dt><dd>{money(reference.bid)} / {money(reference.ask)}</dd></div>
          <div><dt>Displayed bid / ask size (units)</dt><dd>{reference.bid_size??"—"} / {reference.ask_size??"—"}</dd></div>
          <div><dt>Event / receipt (sequence {reference.sequence})</dt><dd className="mn-rank-quote-times"><QuoteTimes q={reference}/></dd></div>
          <div><dt>Synthetic instrument version</dt><dd><code>{reference.instrument_version}</code></dd></div>
        </dl>:<p>No frozen reference quote is available.</p>}
        <p>The frozen quote was a decision input, not an entry.</p>
      </section>
      <section aria-label="Frozen stress inputs">
        <h5>Frozen stress inputs</h5>
        {issue&&<p>{money(issue.fee_paise_per_side/100)} fee per side; {issue.stress_ticks_per_side} adverse tick per
          side in stress. No stop or fee schedule inferred.</p>}
        {scenarios.length?<ol aria-label="Six stressed scenarios">{scenarios.map((net,i)=>
          <li key={i} data-pnl={signed(net)}>Shock {i+1}: {money(net)}</li>)}</ol>:
          <p>No stress values were produced for this candidate.</p>}
      </section>
    </div>
    <section aria-label="Revealed quote provenance">
      <h5>Revealed quote provenance</h5>
      {!reviewed?<p>Outcomes and later receipts stay hidden until the ranked review is revealed.</p>:
        !o?<p>No review was available for this rejected contract pair.</p>:<>
          <p>{o.status==="matured"?"Priced from eligible synthetic quote sides.":outcomeLabel(o)}.
            These are counterfactual quotes, without fills, stops or orders.</p>
          {o.status==="matured"&&<p>Midpoint comparison <b data-pnl={signed(o.midpoint_pnl_inr)}>{money(o.midpoint_pnl_inr)}</b> ·
            quote-side net <b data-pnl={signed(o.net_inr)}>{money(o.net_inr)}</b> ·
            stressed net <b data-pnl={signed(o.stressed_inr)}>{money(o.stressed_inr)}</b>.</p>}
          {o.status==="unpriced_exit"&&<p>No exit bid was selected. Net remains unavailable.
            Conservative loss bound: <b data-pnl={signed(o.conservative_floor_inr)}>{money(o.conservative_floor_inr)}</b>.</p>}
          {receipts.length?<div className="mn-decision-scroll"><table className="mn-rank-receipts" aria-label="Recorded quote receipts">
            <thead><tr><th scope="col">Sequence</th><th scope="col">Event and receipt (UTC)</th>
              <th scope="col">Bid / ask per unit</th><th scope="col">Bid / ask size (units)</th><th scope="col">Replay use</th></tr></thead>
            <tbody>{receipts.map(q=><tr key={q.sequence} data-sequence={q.sequence}>
              <th scope="row">{q.sequence}</th><td><QuoteTimes q={q}/></td><td>{money(q.bid)} / {money(q.ask)}</td>
              <td>{q.bid_size??"—"} / {q.ask_size??"—"}</td><td>{useOf(q)}</td>
            </tr>)}</tbody>
          </table></div>:<p>No quote receipts were recorded in the review windows.</p>}
        </>}
    </section>
  </section>;
}

function EvidenceTable({result,selected,choose}:{
  result:Ranking;selected:string|null;choose:(next:string|null)=>void;
}){
  const b=result.book, review=result.review;
  const byContract=new Map<string,Outcome>();
  const rows=[...b.candidates].sort((a,c)=>(a.illustrative_rank??13)-(c.illustrative_rank??13));
  const inspected=b.candidates.find(c=>c.contract===selected);
  const group=selected?b.pairs.findIndex(p=>p.contracts.includes(selected)):-1;
  const leg=group>=0&&b.pairs[group].contracts[1]===selected?1:0;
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
            data-selected={b.selected_contract===c.contract} data-inspected={selected===c.contract}>
            <td>{c.illustrative_rank??"—"}</td>
            <th scope="row"><button className="mn-rank-contract" type="button" aria-label={"Inspect "+c.contract}
              aria-expanded={selected===c.contract} aria-controls="mn-ranked-contract-quote"
              onClick={()=>choose(selected===c.contract?null:c.contract)}>
              {c.strike.toLocaleString("en-IN")} {c.side} <small>{c.contract}</small>
            </button></th>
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
    {inspected&&group>=0&&<ContractInspector row={inspected} pair={b.pairs[group]} leg={leg}
      review={review?.pairs[group]} reviewed={!!review} close={()=>choose(null)}/>}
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
  const [selected,select]=useState<string|null>(()=>restore?
    contract.safeParse(new URL(window.location.href).searchParams.get(contractQuery)).data??null:null);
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
      const inspected=url.searchParams.get(contractQuery);
      if(inspected&&!value.book.candidates.some(c=>c.contract===inspected)){
        url.searchParams.delete(contractQuery);
        select(null);
      }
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
  function inspect(next:string|null){
    const url=new URL(window.location.href);
    if(next)url.searchParams.set(contractQuery,next);
    else url.searchParams.delete(contractQuery);
    window.history.replaceState(window.history.state,"",url);
    select(next);
  }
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
      <EvidenceTable result={result} selected={selected} choose={inspect}/>
      <div className="mn-rank-actions">
        <a download href={base+"/"+result.id+"/export"}><Download aria-hidden="true" size={14}/> Export ranked evidence</a>
        {!result.review&&<button disabled={busy} onClick={()=>start({mode:"review",frozen:result})}>
          {busy?"Reviewing ranked quotes…":"Reveal ranked quote outcomes"}
        </button>}
      </div>
    </>}
  </section>;
}
