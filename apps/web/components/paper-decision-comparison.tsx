'use client';

import {useState} from 'react';
import {paperApi} from '@/lib/paper-trading';

type Comparison = {
  decision_at:string; opened_at:string; marked_at:string; event_hash:string;
  targets:Record<string,number>; weights:Record<string,number>;
};
type Evidence = {
  observations:number; matched_weight_observations:number; mean_absolute_weight_deviation:number|null;
  latest_weight_comparison:Comparison|null; ledger_head:string;
};
const time=(iso:string)=>new Date(iso).toISOString().slice(0,19).replace('T',' ');
const percent=(value:number)=>(value*100).toFixed(2)+'%';

export function PaperDecisionComparison({id}:{id:string}){
  const [report,setReport]=useState<Evidence|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  async function load(){
    setBusy(true);
    setError('');
    try{setReport(await paperApi<Evidence>(`/deployments/${id}/evidence`));}
    catch(e){setReport(null);setError((e as Error).message);}
    finally{setBusy(false);}
  }
  const row=report?.latest_weight_comparison;
  return <section aria-label="Decision and holdings" className="min-w-0 space-y-3 rounded border p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3>Decision and holdings</h3>
      <button className="button secondary" disabled={busy} onClick={()=>void load()}>
        {busy?'Reading ledger…':report?'Refresh comparison':'Compare positions'}
      </button>
    </div>
    {error&&<p role="alert" className="break-words">{error}</p>}
    {report&&<p className="text-sm">{report.matched_weight_observations} of {report.observations} marks matched a prior target.
      {report.mean_absolute_weight_deviation!==null&&<> Mean total absolute gap <strong>{(report.mean_absolute_weight_deviation*100).toFixed(2)} pp</strong>.</>}</p>}
    {report&&!row&&<p className="text-sm">No eligible comparison yet. An active strategy must set target weights before a later bar opens. Order-only strategies have no weight comparison.</p>}
    {report&&row&&<>
      <dl className="grid gap-2 text-sm sm:grid-cols-3">
        <div><dt>Decision · UTC</dt><dd>{time(row.decision_at)}</dd></div>
        <div><dt>Bar open · UTC</dt><dd>{time(row.opened_at)}</dd></div>
        <div><dt>Closing mark · UTC</dt><dd>{time(row.marked_at)}</dd></div>
      </dl>
      <table className="w-full table-fixed text-right text-xs tabular-nums sm:text-sm">
        <thead><tr><th className="w-[28%] text-left">Symbol</th><th>Prior target</th><th>Held at close</th><th>Gap (pp)</th></tr></thead>
        <tbody>{Object.entries(row.targets).map(([symbol,target])=>
          <tr key={symbol} className="border-t"><th className="break-all py-2 text-left">{symbol}</th>
            <td>{percent(target)}</td><td>{percent(row.weights[symbol])}</td>
            <td>{((row.weights[symbol]-target)*100).toFixed(2)}</td></tr>)}</tbody>
      </table>
      <p className="text-xs text-muted-foreground">Latest matched bar. The gap is held weight minus prior target in percentage points. Sleeve weights use closing NAV. The mean sums absolute gaps across securities on each matched bar.</p>
      <details><summary>Comparison evidence</summary>
        <p className="break-all text-xs">Mark {row.event_hash}</p><p className="break-all text-xs">Ledger {report.ledger_head}</p>
      </details>
    </>}
  </section>;
}
