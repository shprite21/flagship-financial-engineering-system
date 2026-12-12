'use client';
import {useState} from 'react';
import {NativeSelect,NativeSelectOption} from '@/components/ui/native-select';

type Formation={formation:string;eligible:number;unavailable:number;ties:number;selected:string[]};
type Filing={asset:string;formation:string;score:number|null;rank:number|null;status:string;filed?:string;period_end?:string;
  income_usd?:number;assets_usd?:number;accessions?:string[]};
const millions=new Intl.NumberFormat('en-US',{maximumFractionDigits:2});

export function ProfitabilityInspector({formations,filings,issuers}:{formations:Formation[];filings:Filing[];issuers:Record<string,string>}) {
  const [index,setIndex]=useState(0),[symbol,setSymbol]=useState('');
  const month=formations[index];
  if(!month)return null;
  const rows=filings.filter(row=>row.formation===month.formation);
  const row=rows.find(r=>r.asset===symbol)??rows[0];
  if(!row)return null;
  const cik=issuers[row.asset];
  return <section className="space-y-3" aria-label="Profitability filing inspector">
    <h3>What was known at formation?</h3>
    <div className="flex flex-wrap gap-3">
      <label>Monthly formation<NativeSelect value={index} onChange={e=>setIndex(Number(e.target.value))}>
        {formations.map((f,i)=><NativeSelectOption key={f.formation} value={i}>{f.formation}</NativeSelectOption>)}</NativeSelect></label>
      <label>Filing issuer<NativeSelect value={row.asset} onChange={e=>setSymbol(e.target.value)}>
        {rows.map(r=><NativeSelectOption key={r.asset} value={r.asset}>{r.asset}</NativeSelectOption>)}</NativeSelect></label>
    </div>
    <p>{month.eligible} eligible · {month.unavailable} unavailable · {month.ties} tied beyond the first.
      {' '}Selected for the next close: {month.selected.join(', ')||'cash'}.</p>
    <p>{row.asset} · {row.status}{row.rank!==null && <> · rank {row.rank} of {month.eligible} (highest is best)</>}</p>
    {row.score!==null && row.income_usd!=null && row.assets_usd!=null &&
      <p>Net income of ${millions.format(row.income_usd/1e6)} million divided by year-end assets of ${millions.format(row.assets_usd/1e6)} million
        {' '}gave an annual profitability score of {(row.score*100).toFixed(2)}%.</p>}
    {row.filed&&<p>Fiscal period ended {row.period_end}. Filed {row.filed}. This study first uses a filing on a later calendar date.</p>}
    {cik && row.accessions?.map(a=><a key={a} className="block underline" href={'https://www.sec.gov/Archives/edgar/data/'+Number(cik)+'/'+a.replaceAll('-','')+'/'+a+'-index.htm'}
      target="_blank" rel="noreferrer">SEC filing {a}</a>)}
  </section>;
}
