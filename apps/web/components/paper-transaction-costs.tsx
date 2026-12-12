'use client';
import {useState} from 'react';
import {paperApi} from '@/lib/paper-trading';

type PriceCost = number | null;
type CostOrder = {
  sleeve:string; order_id:string; side:string; symbol:string; status:string; filled_quantity:number; quantity:number;
  decision_at:string; decision_bar:string; decision_price:PriceCost; arrival_at:string|null;
  arrival_quote:{bid:number;ask:number;at:string;received_at:string;source:string}|null;
  terminal_bar:string|null; terminal_mark:PriceCost; split_at_termination:boolean;
  filled_price_cost:PriceCost; fees:number; decision_to_arrival:PriceCost; arrival_to_fill:PriceCost;
  opportunity_cost:PriceCost; total_shortfall:PriceCost;
};
type Report = {currency:string;orders:CostOrder[];ledger_head:string};
const utcTime=(value:string)=>new Date(value).toISOString().slice(0,19).replace('T',' ')+' UTC';

export function PaperTransactionCosts({id}:{id:string}) {
  const [report,setReport]=useState<Report|null>(null),[selected,setSelected]=useState(0);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const load=async()=>{
    setBusy(true);
    setError('');
    try {
      const data=await paperApi<Report>(`/deployments/${id}/transaction-costs`);
      setReport(data);
      setSelected(0);
    } catch(e) {setError((e as Error).message);}
    finally {setBusy(false);}
  };
  const row=report?.orders[selected];
  const cash=(n:PriceCost)=>n===null?'Unavailable':new Intl.NumberFormat(undefined,{style:'currency',currency:report!.currency}).format(n);
  return <section aria-label="Simulated transaction costs" className="min-w-0 space-y-3 rounded border p-3">
    <h3>Simulated transaction costs</h3>
    <button type="button" className="button secondary" disabled={busy} onClick={()=>void load()}>
      {busy?'Reading ledger…':report?'Refresh order costs':'Inspect order costs'}</button>
    {error&&<p role="alert">{error}</p>}
    {report&&!report.orders.length&&<p>The ledger has no orders.</p>}
    {report&&row&&<>
      <label className="grid gap-1">Paper order<select className="w-full min-w-0 rounded border p-2" value={selected} onChange={e=>setSelected(Number(e.target.value))}>
        {report.orders.map((r,i)=><option key={r.sleeve+r.order_id} value={i}>{r.symbol} · {r.side} {r.quantity} · {utcTime(r.decision_at)} · sleeve {r.sleeve}</option>)}
      </select></label>
      <p>{row.filled_quantity} of {row.quantity} shares filled · {row.status}. Positive amounts are costs. Negative amounts are savings.</p>
      <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1 text-sm">
        {([['Filled price difference',row.filled_price_cost],['Modeled fees',row.fees],['Unfilled opportunity cost',row.opportunity_cost],
          ['Total implementation shortfall',row.total_shortfall]] as [string,PriceCost][]).map(([label,value])=>
          <div className="contents" key={label}><dt>{label}</dt><dd className="text-right">{cash(value)}</dd></div>)}
      </dl>
      <h4>Breakdown of the filled price difference</h4>
      <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 text-sm">
        <dt>Decision to arrival</dt><dd className="text-right">{cash(row.decision_to_arrival)}</dd>
        <dt>Arrival to fill</dt><dd className="text-right">{cash(row.arrival_to_fill)}</dd>
      </dl>
      <p className="break-words text-xs">Decision mark {cash(row.decision_price)} · {utcTime(row.decision_bar)}.
        {' '}{row.arrival_quote?`Opening bid ${cash(row.arrival_quote.bid)} / ask ${cash(row.arrival_quote.ask)} · ${row.arrival_quote.source} · ${utcTime(row.arrival_quote.at)}. Received ${utcTime(row.arrival_quote.received_at)}.`:
          row.arrival_at?`The feed recorded no opening quote for the first eligible bar at ${utcTime(row.arrival_at)}.`:'The ledger has no eligible arrival benchmark.'}
        {' '}{row.split_at_termination?'A split cancelled the order. The remaining shares have no comparable terminal mark.':
          row.terminal_bar?`Last known mark at termination ${cash(row.terminal_mark)} · ${utcTime(row.terminal_bar)}.`:'The order has no terminal mark yet.'}</p>
      <details><summary>Evidence identifiers</summary><p className="break-all text-xs">Order {row.order_id} · Ledger {report.ledger_head}</p></details>
    </>}
  </section>;
}
