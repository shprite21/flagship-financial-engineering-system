"use client";

import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { z } from "zod";

const endpoint="/integrations/engine/api/research/monument/rehearsal/verify";
const maxBytes=512_000;
const hash=z.string().regex(/^[a-f0-9]{64}$/);
const amount=z.number().finite().int().safe();
const count=amount.nonnegative();
const instant=z.string().datetime({offset:true});
const event=z.object({
  event_id:hash,clock:instant,type:z.enum(["paper-entry","paper-exit"]),sequence:count,
  signed_lots:z.union([z.literal(1),z.literal(-1)]),premium:z.number().finite().positive(),
  fee_paise:count,cash_after_paise:count,quote_sequence:count,
});
const receipt=z.object({
  sequence:count,window:z.enum(["entry","exit"]),event:instant,source_received:instant,
  simulated_received:instant.nullable(),fault:z.string().nullable(),passes_book_checks:z.boolean(),
  quote_rejections:z.array(z.string()),
});
const stages=["issue","entry","exit"] as const;
const phase=z.object({
  id:hash,stage:z.enum(stages),status:z.enum(["entry_pending","entry_expired","entry_limit_exceeded","exit_pending","open_unpriced","closed"]),
  cutoff:instant,source_prefix_sha256:hash,open_lots:z.union([z.literal(0),z.literal(1)]),
  ending_cash_paise:count,reserved_paise:count,gross_capital_at_risk_paise:count,realized_pnl_paise:amount.nullable(),
  events:z.array(event).max(2),receipts:z.array(receipt).max(64),
});
const view=z.object({
  id:hash,issue_id:hash,plan_id:hash,source:hash,contract_version:hash,
  classification:z.literal("synthetic-offline-paper"),verified:z.literal(true),
  execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),
  contract:z.string().regex(/^[A-Z0-9._:-]{1,72}$/),side:z.enum(["CE","PE"]),scenario:z.string(),
  strike:z.number().positive(),expiry:instant,lot:count.positive(),multiplier:count.positive(),
  starting_cash_paise:count,max_loss_paise:count,fee_paise_per_side:count,entry_limit:z.number().finite().positive(),
  phases:z.array(phase).min(1).max(3),
}).refine(v=>v.phases.every((p,i)=>p.stage===stages[i]&&
  p.events.every(e=>Date.parse(e.clock)<=Date.parse(p.cutoff))&&
  p.receipts.every(q=>Date.parse(q.source_received)<=Date.parse(p.cutoff))));
type View=z.infer<typeof view>;
type Phase=z.infer<typeof phase>;

const phaseLabel={issue:"Frozen issue",entry:"Entry window",exit:"Exit window"};
const statusLabel={entry_pending:"Entry pending",entry_expired:"Entry expired",
  entry_limit_exceeded:"Entry limit exceeded",exit_pending:"Exit pending",
  open_unpriced:"Open · exit unpriced",closed:"Closed"};
const currency=new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",minimumFractionDigits:2,maximumFractionDigits:2});
const money=(paise:number)=>currency.format(paise/100);
const clock=(s:string)=>new Date(s).toISOString().replace("T"," ").replace("Z"," UTC");
const label=(s:string)=>s.replaceAll("_"," ");
const sign=(n:number|null)=>n===null||n===0?undefined:n>0?"up":"down";

function When({value}:{value:string|null}){
  return value===null?<span>—</span>:<time dateTime={value}>{clock(value)}</time>;
}

function PhaseView({p}:{p:Phase}){
  return <section aria-label="Selected rehearsal checkpoint">
    <h3>{phaseLabel[p.stage]} · <span data-rehearsal-status={p.status}>{statusLabel[p.status]}</span></h3>
    <p>Virtual cutoff <When value={p.cutoff}/></p>
    <dl className="mn-rehearsal-metrics">
      <div><dt>Open lots</dt><dd>{p.open_lots}</dd></div>
      <div><dt>Virtual cash</dt><dd>{money(p.ending_cash_paise)}</dd></div>
      <div><dt>Reserved</dt><dd>{money(p.reserved_paise)}</dd></div>
      <div><dt>Gross capital at risk</dt><dd>{money(p.gross_capital_at_risk_paise)}</dd></div>
      <div><dt>Realized P&amp;L</dt><dd data-pnl={sign(p.realized_pnl_paise)}>
        {p.realized_pnl_paise===null?"Not realized":money(p.realized_pnl_paise)}</dd></div>
    </dl>
    <h4>Ledger-backed simulated events</h4>
    {p.events.length===0?<p>No simulated fills recorded through this cutoff.</p>:
      <div className="mn-decision-scroll"><table aria-label="Ledger-backed simulated events">
        <thead><tr><th scope="col">Event</th><th scope="col">Simulated event clock</th>
          <th scope="col">Quote sequence</th><th scope="col">Lots</th><th scope="col">Premium per unit</th>
          <th scope="col">Fee</th><th scope="col">Cash after</th></tr></thead>
        <tbody>{p.events.map(e=><tr key={e.event_id} data-ledger-event={e.type}>
          <th scope="row"><span aria-hidden="true">{e.type==="paper-entry"?"▲ ":"■ "}</span>
            {e.type==="paper-entry"?"Simulated entry":"Simulated exit"}<small>{e.event_id.slice(0,12)}</small></th>
          <td><When value={e.clock}/></td><td>{e.quote_sequence}</td><td>{e.signed_lots}</td>
          <td>{currency.format(e.premium)}</td><td>{money(e.fee_paise)}</td><td>{money(e.cash_after_paise)}</td>
        </tr>)}</tbody>
      </table></div>}
    <details>
      <summary>Receipt provenance · {p.receipts.length} observed</summary>
      {p.receipts.length===0?<p>No quote receipts in this phase.</p>:
        <div className="mn-decision-scroll"><table aria-label="Rehearsal receipt provenance">
          <thead><tr><th scope="col">Phase / sequence</th><th scope="col">Quote event</th><th scope="col">Source receipt</th>
            <th scope="col">Simulated receipt</th><th scope="col">Fault and book checks</th></tr></thead>
          <tbody>{p.receipts.map(q=><tr key={q.sequence} data-rehearsal-receipt={q.sequence}>
            <th scope="row">{q.window} {q.sequence}</th>
            <td><When value={q.event}/></td><td><When value={q.source_received}/></td><td><When value={q.simulated_received}/></td>
            <td>{q.fault?label(q.fault)+" · ":""}{q.passes_book_checks?"Passed synthetic book checks":
              q.quote_rejections.map(label).join("; ")||"Rejected"}</td>
          </tr>)}</tbody>
        </table></div>}
      <p>Passing book checks does not mean a quote was selected. The event ledger identifies the exact pricing receipt.</p>
    </details>
    <details>
      <summary>Checkpoint identity</summary>
      <p>Checkpoint <code>{p.id}</code></p><p>Received source prefix <code>{p.source_prefix_sha256}</code></p>
    </details>
  </section>;
}

export function RehearsalLedger({close}:{close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const active=useRef<AbortController|null>(null);
  const [value,setValue]=useState<View>();
  const [position,select]=useState(0);
  const [busy,working]=useState(false);
  const [error,fail]=useState("");
  useEffect(()=>{
    const modal=dialog.current!;
    modal.showModal();
    return ()=>{active.current?.abort();modal.close();};
  },[]);
  async function open(file:File){
    active.current?.abort();
    setValue(undefined);fail("");working(false);
    if(file.size>maxBytes){fail("Use a journal JSON no larger than 512,000 bytes.");return;}
    const controller=new AbortController();
    active.current=controller;
    const timer=setTimeout(()=>controller.abort("timeout"),45_000);
    working(true);
    try{
      const r=await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},
        signal:controller.signal,cache:"no-store",body:file});
      if(!r.ok)throw Error("Rehearsal verification failed");
      const verified=view.parse(await r.json());
      if(controller.signal.aborted)return;
      setValue(verified);select(verified.phases.length-1);
    }catch{
      if(!controller.signal.aborted||controller.signal.reason==="timeout")
        fail("Couldn’t verify this journal. Choose an unchanged synthetic export from the matching engine version.");
    }finally{
      clearTimeout(timer);
      if(active.current===controller&&(!controller.signal.aborted||controller.signal.reason==="timeout"))working(false);
    }
  }
  return <dialog ref={dialog} className="mn-log mn-breadth mn-rehearsal" aria-labelledby="mn-rehearsal-title"
    onCancel={e=>{e.preventDefault();close();}}>
    <div className="mn-log-title"><h2 id="mn-rehearsal-title">Rehearsal ledger</h2>
      <span>Synthetic only · NO SIGNAL · Execution disabled</span>
      <button aria-label="Close rehearsal ledger" onClick={close}><X size={16}/></button></div>
    <p>Choose a JSON export from the local rehearsal journal, not its SQLite database. The local engine replays and
      reconciles it before display. This viewer does not save the file, start a position or contact a broker.</p>
    <label className="mn-rehearsal-file">Journal JSON
      <input aria-label="Journal JSON" type="file" accept=".json,application/json"
        onChange={e=>{const file=e.currentTarget.files?.[0];e.currentTarget.value="";if(file)void open(file);}}/>
    </label>
    {busy&&<p role="status">Verifying the synthetic journal…</p>}
    {error&&<p role="alert">{error}</p>}
    {value&&<>
      <p role="status">Verified by the local synthetic replay and accounting checks.</p>
      <p><b>{value.contract}</b> · {value.strike.toLocaleString("en-IN")} {value.side} · expiry <When value={value.expiry}/>
        {" · "}{value.lot} units per lot · multiplier {value.multiplier}.</p>
      <p>Scenario: {label(value.scenario)} · starting cash {money(value.starting_cash_paise)} · risk cap {money(value.max_loss_paise)}
        {" · "}registered limit {currency.format(value.entry_limit)} per unit · modeled fee {money(value.fee_paise_per_side)} per side.</p>
      <p>No broker acknowledgement, native account, stop, target, or live quote is represented.</p>
      <div className="mn-rehearsal-phases" role="group" aria-label="Rehearsal checkpoints">
        {value.phases.map((p,i)=><button key={p.id} type="button" aria-pressed={position===i} onClick={()=>select(i)}>
          {phaseLabel[p.stage]}</button>)}
      </div>
      <PhaseView key={value.phases[position].id} p={value.phases[position]}/>
      <details><summary>Journal evidence</summary>
        <p>Bundle <code>{value.id}</code></p><p>Frozen issue <code>{value.issue_id}</code></p>
        <p>Plan <code>{value.plan_id}</code></p><p>Calculation source <code>{value.source}</code></p>
        <p>Contract version <code>{value.contract_version}</code></p>
      </details>
    </>}
  </dialog>;
}
