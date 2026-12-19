"use client";

import { useEffect, useRef, useState } from "react";
import { loadCoverage, type Coverage } from "@/lib/monument";
import { readUpstoxReceipt, type UpstoxReceipt } from "@/lib/monument-data-evidence";

const timestamp=(value:string)=>value.replace("T"," ").replace(/(?:Z|\+00:00)$/," UTC");
const integer=(n:number)=>n.toLocaleString("en-IN");

function DailyEvidence({archive,selected,select,problem,retry}:{
  archive?:Coverage;selected:string;select:(session:string)=>void;problem:boolean;retry:()=>void;
}){
  const chosen=archive?.reports.find(report=>report.session===selected)??archive?.reports.at(-1);
  return <section aria-label="NSE end-of-day evidence">
    <h4>NSE end-of-day archive</h4>
    <p>Retrospective coverage only. A final daily report does not supply intraday bid/ask, size or exchange book timestamps.</p>
    {problem?<p role="alert">Saved daily archive evidence is unavailable. <button type="button" onClick={retry}>Retry archive</button></p>:
      !chosen?<p role="status">Checking the retained NSE reports…</p>:<>
        <label>Archived NSE session <select value={chosen.session} aria-label="Archived NSE session"
          onChange={e=>select(e.target.value)}>
          {[...(archive?.reports??[])].reverse().map(report=><option key={report.session} value={report.session}>{report.session}</option>)}
        </select></label>
        <dl>
          <div><dt>Exchange session</dt><dd>{chosen.session}</dd></div>
          <div><dt>Local archive receipt</dt><dd><time dateTime={chosen.received}>{timestamp(chosen.received)}</time></dd></div>
          <div><dt>Exchange book clock</dt><dd>Not supplied</dd></div>
          <div><dt>Authorization</dt><dd>Retained archive review only. No permission for a new sample is established here.</dd></div>
          <div><dt>Reported rows</dt><dd>{integer(chosen.expiries.reduce((n,e)=>n+e.calls+e.puts,0))} option rows;
            {" "}{integer(chosen.futures.length)} reported futures maturities. Full listing coverage is not established.</dd></div>
        </dl>
        <details><summary>Daily archive provenance</summary>
          <p>Report fingerprint <code>{chosen.archive}</code></p>
          <p>Dated identity map <code>{chosen.identity_map}</code></p>
        </details>
      </>}
  </section>;
}

function ChainEvidence({sample}:{sample:UpstoxReceipt}){
  const golden=sample.classification==="synthetic-golden";
  const counts=sample.counts;
  return <div className="mn-rest-evidence">
    <p role="status">{golden?"Synthetic golden receipt":"Private sampled REST receipt"} · Schema accepted locally</p>
    <dl>
      <div><dt>Expiry</dt><dd>{sample.expiry}</dd></div>
      <div><dt>Request started (local)</dt><dd><time dateTime={sample.request_started_at}>{timestamp(sample.request_started_at)}</time></dd></div>
      <div><dt>HTTP response received (local)</dt><dd><time dateTime={sample.received_at}>{timestamp(sample.received_at)}</time></dd></div>
      <div><dt>Exchange book clock</dt><dd>Unknown</dd></div>
      <div><dt>Exchange sequence</dt><dd>Not supplied</dd></div>
      <div><dt>Identity evidence</dt><dd>Receipt reports reconciliation to its local contract master.</dd></div>
      <div><dt>Authorization</dt><dd>{golden?"Golden fixture only. No authenticated access shown.":
        "File reports an accepted HTTP response. Account entitlement and purpose, retention and sharing rights are not verified here."}</dd></div>
      <div><dt>Observed scope</dt><dd>{integer(counts.strikes)} strikes · {integer(counts.contracts_observed)} option legs ·
        {" "}{integer(counts.contract_master)} master contracts</dd></div>
      <div><dt>Book capability in this sample</dt><dd>{integer(counts.two_sided_books)} two-sided ·
        {" "}{integer(counts.unavailable_books)} unavailable · {integer(counts.locked_books)} locked ·
        {" "}{integer(counts.crossed_books)} crossed</dd></div>
      <div><dt>Coverage gaps</dt><dd>{integer(counts.absent_legs)} absent legs ·
        {" "}{integer(counts.master_unseen_contracts)} unseen master contracts</dd></div>
    </dl>
    <details><summary>Local receipt provenance</summary>
      <p>{sample.endpoint} · Owner-private summary; no exchange event timestamps or sequence were admitted.</p>
      <p>Snapshot fingerprint <code>{sample.snapshot_id}</code>. A fingerprint is not proof of rights, freshness or a fill.</p>
    </details>
  </div>;
}

export function DataEvidence(){
  const [scope,choose]=useState<"daily"|"rest">("daily");
  const [archive,setArchive]=useState<Coverage>();
  const [archiveProblem,failArchive]=useState(false);
  const [retry,retryArchive]=useState(0);
  const [selected,select]=useState("");
  const [sample,setSample]=useState<UpstoxReceipt>();
  const [loading,working]=useState(false);
  const [sampleProblem,failSample]=useState(false);
  const revision=useRef(0);
  useEffect(()=>{
    if(scope!=="daily"||archive)return;
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort("timeout"),12000);
    let current=true;
    void loadCoverage(controller.signal).then(value=>{
      if(current){setArchive(value);failArchive(false);}
    }).catch(()=>{
      if(current)failArchive(true);
    }).finally(()=>clearTimeout(timer));
    return ()=>{current=false;controller.abort();clearTimeout(timer);};
  },[scope,archive,retry]);
  useEffect(()=>()=>{revision.current++;},[]);
  async function open(file:File){
    const observed=++revision.current;
    setSample(undefined);failSample(false);working(true);
    try{
      const parsed=await readUpstoxReceipt(file);
      if(observed===revision.current)setSample(parsed);
    }catch{if(observed===revision.current)failSample(true);}
    finally{if(observed===revision.current)working(false);}
  }
  function clear(){
    revision.current++;setSample(undefined);failSample(false);working(false);
  }
  return <section className="mn-data-evidence" aria-labelledby="mn-data-evidence-title">
    <h3 id="mn-data-evidence-title">NIFTY data evidence</h3>
    <div role="group" aria-label="NIFTY evidence source" className="mn-data-evidence-sources">
      <button type="button" aria-pressed={scope==="daily"} onClick={()=>choose("daily")}>NSE end of day</button>
      <button type="button" aria-pressed={scope==="rest"} onClick={()=>choose("rest")}>Upstox REST chain</button>
    </div>
    {scope==="daily"?<DailyEvidence archive={archive} selected={selected} select={select} problem={archiveProblem}
      retry={()=>{failArchive(false);retryArchive(n=>n+1);}}/>:
      <section aria-label="Upstox REST chain evidence">
        <h4>Upstox sampled REST chain</h4>
        <p>The <a href="https://upstox.com/developer/api-documentation/get-pc-option-chain/" target="_blank"
          rel="noreferrer">provider schema</a> documents quote sides and displayed sizes, not an exchange book clock or a sequenced feed.
          Local HTTP timing cannot establish the age of either side, continuity or executable liquidity.</p>
        <p>Select only the redacted receipt generated by the local checker. Raw chain responses, credentials and contract files are not accepted.
          The selected summary stays in this browser and does not activate a provider.</p>
        <div className="mn-data-evidence-file">
          <label>Redacted receipt <input aria-label="Read redacted Upstox receipt" type="file" accept=".json,application/json"
            onChange={e=>{const file=e.currentTarget.files?.[0];e.currentTarget.value="";if(file)void open(file);}}/></label>
          {(sample||sampleProblem||loading)&&<button type="button" onClick={clear}>Clear receipt</button>}
        </div>
        {loading&&<p role="status">Checking redacted receipt format…</p>}
        {sampleProblem&&<p role="alert">Choose a supported redacted Upstox receipt, not raw provider data.</p>}
        {!sample&&!loading&&!sampleProblem&&<p>No local sample reviewed. Account access and usage rights remain unverified.</p>}
        {sample&&<ChainEvidence sample={sample}/>}
      </section>}
    <p><b>NO SIGNAL · Execution disabled.</b> Neither source is an admitted intraday or fill-replay feed.</p>
  </section>;
}
