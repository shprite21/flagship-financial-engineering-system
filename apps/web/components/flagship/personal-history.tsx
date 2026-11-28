'use client';
import {useEffect,useMemo,useState} from 'react';
import {CartesianGrid,Legend,Line,LineChart,ResponsiveContainer,Tooltip,XAxis,YAxis} from 'recharts';
import {comparisonColor,performanceTone} from '@/lib/performance-colors';
import {api} from './personal-import';
import {flagshipModules} from '@/lib/flagship/modules';

type SeriesPoint={date:string;nav:number|null;invested:number|null;contributions:number|null;cash:number|null;stock:number|null;etf:number|null;fund:number|null;coverage:string;reasons:string[]};
type HoldingPoint={date:string;units:number;cost:number|null;mark:number|null;activity?:{kind:string;quantity:string;row?:number}[]};
export type History={series:SeriesPoint[];earliest:Record<string,string>;instruments:Record<string,string>;timelines:Record<string,HoldingPoint[]>};
const rupees=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2});
const money=(v:unknown)=>typeof v==='number'?rupees.format(v):'—';
const colors=['#60a5fa','#f5f5f5','#a78bfa','#fbbf24'];
const portfolio=[['nav','Total portfolio'],['invested','Open investment cost'],['contributions','Net external contributions']];
const products=[['stock','Stocks'],['etf','ETFs'],['fund','Mutual funds']];

type Observation={date:string;label:string;scope:string;values:Record<string,unknown>};
export function BrokerAllocation({observations}:{observations:Observation[]}){
 const exposure=observations.find(o=>Array.isArray(o.values.equity_debt_gold_silver_pct));
 const cap=observations.find(o=>o.values.concentration_percent);
 if(!exposure&&!cap)return null;
 const equity=exposure?.values.equity_debt_gold_silver_pct as number[]|undefined;
 const rank=Object.entries((cap?.values.concentration_percent??{}) as Record<string,number>);
 return <section className="panel pp-panel"><h2>Groww allocation · {exposure?.date??cap?.date}</h2><div className="pp-split">
 <div><h3>Asset allocation</h3>{equity?.map((v,i)=><div className="pp-exposure" key={i}><div><span>{['Equity','Debt','Gold and silver'][i]}</span><strong>{v}%</strong></div><div className="pp-track"><i style={{width:v+'%',background:comparisonColor(i)}}/></div></div>)}
 {cap&&<><h3>Classified equity by market cap</h3><table><thead><tr><th>Size</th><th>Share</th><th>Current</th><th>Invested</th></tr></thead><tbody>{['large','mid','small'].map(k=>{const a=cap.values[k];return Array.isArray(a)?<tr key={k}><td>{k}</td><td>{a[0]}%</td><td>{money(a[1])}</td><td>{money(a[2])}</td></tr>:null;})}</tbody></table></>}</div>
 <div><h3>Stock concentration</h3>{rank.map(([name,w],i)=><div className="pp-exposure" key={name}><div><span>{name}</span><strong>{w.toFixed(2)}%</strong></div><div className="pp-track"><i style={{width:w+'%',background:comparisonColor(i)}}/></div></div>)}</div></div><small>Broker-reported percentages from the dated allocation screen.</small></section>;
}

export function HistoryChart({history,allocation=false,observations=[]}:{history:History;allocation?:boolean;observations?:Observation[]}){
  const [range,setRange]=useState('All');
  const observed=observations.find(o=>o.label==='Net worth');
  const points=useMemo(()=>{
    if(range==='All'||!history.series.length)return history.series;
    const d=new Date(history.series[history.series.length-1].date+'T00:00:00Z');
    d.setUTCMonth(d.getUTCMonth()-Number(range));
    return history.series.filter(p=>p.date>=d.toISOString().slice(0,10));
  },[history,range]);
  const keys=allocation?products:portfolio;
  return <section className="panel pp-panel"><div className="pp-heading"><h2>{allocation?'Product allocation over time':'Portfolio value and contributions'}</h2>
    <label>Range <select value={range} onChange={e=>setRange(e.target.value)}>{['1','3','6','12','All'].map(v=><option key={v} value={v}>{v==='All'?'All history':v+'M'}</option>)}</select></label></div>
    <ResponsiveContainer width="100%" height={300}><LineChart data={points.map(p=>({...p,broker:observed?.date===p.date?observed.values.current:null}))} margin={{left:12,right:16}}><CartesianGrid stroke="#303741" vertical={false}/>
    <XAxis dataKey="date" minTickGap={50} tick={{fontSize:11}}/><YAxis width={72} tick={{fontSize:11}} tickFormatter={n=>new Intl.NumberFormat('en-IN',{notation:'compact'}).format(n)}/>
    <Tooltip filterNull={false} cursor={{stroke:'#b1b6c1',strokeDasharray:'3 3'}} content={({active,label})=>{
      const p=active?points.find(x=>x.date===label):null;
      return p?<div className="pp-tip"><strong>{p.date}</strong>{keys.map(([k,n],i)=><div key={k} style={{color:colors[i]}}>{n} {money(p[k as keyof SeriesPoint])}</div>)}{observed?.date===p.date&&<div>Groww observation {money(observed.values.current)}</div>}<small>{p.reasons.slice(0,3).join(' · ')||p.coverage}</small></div>:null;
    }}/><Legend/>{keys.map(([k,n],i)=><Line key={k} dataKey={k} name={n} stroke={colors[i]} strokeWidth={i===0?3:1.7} connectNulls={false} dot={k==='nav'?{r:1.3}:false} isAnimationActive={false}/>)}{observed&&!allocation&&<Line name="Groww observation" dataKey="broker" stroke={colors[3]} strokeWidth={0} dot={{r:4,fill:colors[3]}} isAnimationActive={false}/>}</LineChart></ResponsiveContainer>
    <small>Earliest supported valuations · {Object.entries(history.earliest).map(([k,d])=>k.replace('_',' ')+' '+d).join(' · ')}</small></section>;
}

export function HoldingHistory({history,holdings}:{history:History;holdings:{name:string;instrument:string;value:number|null;wrapper:string}[]}){
  const [choice,setChoice]=useState('');
  const selected=choice||holdings[0]?.instrument||Object.keys(history.instruments)[0];
  const points=history.timelines[selected]||[];
  const sorted=holdings.filter(h=>h.value!==null&&h.value>0).sort((a,b)=>b.value!-a.value!);
  const total=sorted.reduce((a,h)=>a+h.value!,0);
  return <div className="pp-split"><section className="panel pp-panel"><h2>Largest marked exposures</h2>{sorted.slice(0,8).map((h,i)=><div className="pp-exposure" key={h.instrument+i}><div><span>{h.name}</span><span>{(100*h.value!/total).toFixed(1)}%</span></div><div className="pp-track"><i style={{width:(100*h.value!/total)+'%',background:comparisonColor(i)}}/></div></div>)}<small>Share of positive, priced positions on the selected date.</small></section>
  <section className="panel pp-panel"><h2>Holding timeline</h2><label>Instrument <select value={selected||''} onChange={e=>setChoice(e.target.value)}>{Object.entries(history.instruments).sort((a,b)=>a[1].localeCompare(b[1])).map(([i,n])=><option key={i} value={i}>{n}</option>)}</select></label>
  <div className="pp-scroll pp-timeline"><table><thead><tr>{['Date','Units','Open cost','Mark','Activity'].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody>{points.slice().reverse().map((p,i)=><tr key={p.date+i}><td>{p.date}</td><td>{p.units}</td><td>{money(p.cost)}</td><td>{money(p.mark)}</td><td>{p.activity?.map(x=>x.kind+' '+x.quantity).join(', ')}</td></tr>)}</tbody></table></div></section></div>;
}

const moduleKeys=['regime','pairs','pricing','risk'];
export function workbenchLink(action:string,id:string){
 const m=flagshipModules.find(m=>m.action===action||(m.document==='derivatives'&&action==='options-pricing'));
 return '?page='+encodeURIComponent(m?.name||'Personal portfolio')+'&study='+encodeURIComponent(id);
}
export function FrozenPortfolio(){
 const [study,setStudy]=useState<{snapshot:string;action:string;as_of:string;snapshot_data:{holdings:{instrument:string;name:string;units:number;value:number|null}[];nav:number|null;cash:number|null}}|null>(null);
 const [error,setError]=useState('');
 useEffect(()=>{const key=new URLSearchParams(window.location.search).get('study');if(!key)return;let active=true;
 void api<NonNullable<typeof study>>('/workbenches/'+encodeURIComponent(key)).then(r=>{if(active)setStudy(r);}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[]);
 if(!study)return error?<p role="alert">{error}</p>:null;
 return <section className="panel pp-panel"><h2>Frozen study portfolio · {study.as_of}</h2><p>{study.action} · {study.snapshot.slice(0,12)} · Cash {money(study.snapshot_data.cash)}</p><table><thead><tr><th>Selected holding</th><th>Units</th><th>Value</th></tr></thead><tbody>{study.snapshot_data.holdings.map((h,i)=><tr key={i}><td>{h.name}</td><td>{h.units}</td><td>{money(h.value)}</td></tr>)}</tbody></table></section>;
}
export function PortfolioLabs({date,positions}:{date:string;positions:{instrument:string;name:string;units:number;wrapper:string}[]}){
 const [module,setModule]=useState('risk'),[selected,setSelected]=useState<string[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [vol,setVol]=useState('0.22'),[rate,setRate]=useState('0.02'),[days,setDays]=useState('30'),[strike,setStrike]=useState('');
 const [saved,setSaved]=useState<{id:string;action:string;as_of:string}[]|null>(null);
 const current=Array.from(new Map(positions.filter(p=>p.units>0).map(p=>[p.instrument,p])).values());
 const options=module==='pricing'||module==='dealer';
 const ids=module==='risk'?current.map(p=>p.instrument):selected.filter(i=>current.some(p=>p.instrument===i));
 async function open(){
  setBusy(true);setError('');
  try{
   if(!ids.length)throw new Error('Select holdings for this study.');
   const assumptions=options?{volatility:Number(vol),rate:Number(rate),maturity_years:Number(days)/365,...(strike?{strike:Number(strike)}:{})}:{};
   const r=await api<{id:string;action:string}>('/workbenches',{module,as_of:date,instruments:ids,assumptions});
   window.location.assign(workbenchLink(r.action,r.id));
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 return <section className="panel pp-panel"><h2>Portfolio workbenches</h2><div className="pp-controls"><label>Workbench<select aria-label="Workbench" value={module} onChange={e=>{setModule(e.target.value);setSelected([]);setError('');}}>{flagshipModules.map((m,i)=><option key={m.action} value={moduleKeys[i]}>{m.name}</option>)}<option value="dealer">Hypothetical market-making scenario</option></select></label></div>
 <div className="pp-choices">{current.map(p=><label key={p.instrument}><input type={options?'radio':'checkbox'} name="portfolio-underlying" checked={ids.includes(p.instrument)} disabled={module==='risk'} onChange={e=>setSelected(options?[p.instrument]:e.target.checked?[...ids,p.instrument]:ids.filter(i=>i!==p.instrument))}/>{p.name}</label>)}</div>
 {options&&<div className="pp-controls">{[['Strike (blank = spot)',strike,setStrike],['Annual volatility',vol,setVol],['Annual rate',rate,setRate],['Calendar days',days,setDays]].map(([n,v,f])=><label key={String(n)}>{String(n)}<input type="number" step="any" value={String(v)} onChange={e=>(f as (v:string)=>void)(e.target.value)}/></label>)}</div>}
 <div className="pp-actions"><button className="button primary" disabled={busy} onClick={()=>void open()}>{busy?'Running study…':'Open in workbench'}</button><button className="button secondary" onClick={()=>void api<typeof saved>('/workbenches').then(setSaved).catch(e=>setError(e.message))}>Saved studies</button></div>
 {error&&<p role="alert">{error}</p>}{saved?.map(s=><p key={s.id}><a href={workbenchLink(s.action,s.id)}>{s.as_of} · {s.action}</a></p>)}</section>;
}

export function Drawdown({points}:{points:{date:string;portfolio_index:number|null}[]}){
 let peak=0;
 const rows=points.map(p=>{if(p.portfolio_index===null)return {date:p.date,drawdown:null};peak=Math.max(peak,p.portfolio_index);return {date:p.date,drawdown:peak?100*(p.portfolio_index/peak-1):null};});
 return <section className="panel pp-panel"><h2>Flow-adjusted drawdown</h2><ResponsiveContainer width="100%" height={175}><LineChart data={rows}><XAxis dataKey="date" minTickGap={60}/><YAxis unit="%"/><Tooltip formatter={v=><span className={performanceTone('drawdown',Number(v))}>{Number(v).toFixed(2)}%</span>}/><Line dataKey="drawdown" name="Drawdown" stroke="#f87171" connectNulls={false} dot={false} isAnimationActive={false}/></LineChart></ResponsiveContainer></section>;
}
