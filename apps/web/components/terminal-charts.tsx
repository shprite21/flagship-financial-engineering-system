"use client";
import { useId, useState } from 'react';
import { PerformancePlot } from './flagship/performance-plot';
import type { Bar } from '@/lib/quant';
export function Sparkline({values,color='#4c88ff',baseline}:{values:number[];color?:string;baseline?:number}) {
  const id=useId().replaceAll(':','');
  const max=Math.max(...values),minValue=Math.min(...values);
  const offset=baseline===undefined||max===minValue?0:(max-baseline)/(max-minValue);
  const stroke=baseline===undefined?color:minValue===baseline&&max===baseline?'#94a3b8':minValue>=baseline?'#4ade80':max<=baseline?'#f87171':`url(#${id})`;
  const min=Math.min(...values),range=Math.max(...values)-min||1;
  return <svg className="sparkline" viewBox="0 0 100 32" aria-hidden="true"><defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset={offset} stopColor="#4ade80"/><stop offset={offset} stopColor="#f87171"/></linearGradient></defs><path d={values.map((x,i)=>`${i?'L':'M'}${i/Math.max(1,values.length-1)*100},${29-(x-min)/range*26}`).join(' ')} fill="none" stroke={stroke} strokeWidth="1.7" /></svg>;
}
export function EquityChart({data,drawdown=false,baseline}:{data:{date:string;value:number;benchmark?:number}[];drawdown?:boolean;baseline?:number}) {
  return <PerformancePlot data={data.map(row=>({date:row.date,value:row.value,...(row.benchmark===undefined?{}:{benchmark:row.benchmark})}))}
    baseline={drawdown?0:baseline??data[0]?.value} percent={drawdown}
    series={[{key:'value',label:drawdown?'Drawdown':'Strategy',primary:true},...(!drawdown&&data.some(row=>row.benchmark!==undefined)?[{key:'benchmark',label:'Buy & hold'}]:[])]} />;
}
export function CandleChart({bars}:{bars:Bar[]}) {
  const [sessions, setSessions] = useState(70);
  const [selectedDate, setSelectedDate] = useState('');
  const data = bars.slice(-sessions);
  const selected = data.find(bar => bar.date === selectedDate) ?? data.at(-1);
  if (!selected) return <p>No daily bars available.</p>;
  const low = Math.min(...data.map(bar => bar.low));
  const high = Math.max(...data.map(bar => bar.high));
  const peakVolume = Math.max(1, ...data.map(bar => bar.volume));
  const step = 810 / data.length;
  const width = Math.min(18, step * .65);
  const x = (index: number) => 10 + (index + .5) * step;
  const y = (price: number) => high === low ? 140 : 250 - (price - low) / (high - low) * 220;
  const index = data.indexOf(selected);
  const ticks = [...new Set([0,.25,.5,.75,1].map(t => Math.round(t * (data.length - 1))))];
  return <figure className="history-inspector">
    <label>Chart window <select value={sessions} onChange={event => setSessions(Number(event.target.value))}>
      {[20,70,250].map(count => <option key={count} value={count}>{count} sessions</option>)}
    </select></label>
    <svg className="candle-chart" viewBox="0 0 900 320" role="img" aria-label="Historical daily candlesticks and relative volume">
      {[0,.25,.5,.75,1].map(t => <g key={t}><line x1="10" x2="820" y1={30+t*220} y2={30+t*220} stroke="#334155" strokeDasharray="3 5"/><text x="826" y={34+t*220} fill="#aab7c8" fontSize="12">{(high-t*(high-low)).toFixed(2)}</text></g>)}
      <line x1={x(index)} x2={x(index)} y1="24" y2="296" stroke="#94a3b8" strokeDasharray="2 3"/>
      {data.map((bar,i) => {
        const color = bar.close === bar.open ? '#94a3b8' : bar.close > bar.open ? '#4cad91' : '#df6f7b';
        const volumeHeight = bar.volume / peakVolume * 28;
        return <g key={bar.date} onPointerEnter={() => setSelectedDate(bar.date)}>
          <rect x={10+i*step} y="25" width={step} height="270" fill="transparent"/>
          <line x1={x(i)} x2={x(i)} y1={y(bar.high)} y2={y(bar.low)} stroke={color}/>
          <rect x={x(i)-width/2} y={Math.min(y(bar.open),y(bar.close))} width={width} height={Math.max(1,Math.abs(y(bar.open)-y(bar.close)))} fill={color}/>
          <rect x={x(i)-width/2} y={295-volumeHeight} height={volumeHeight} width={width} fill={color} opacity=".55"/>
        </g>;
      })}
      {ticks.map(i => <text key={i} x={x(i)} y="315" fill="#aab7c8" fontSize="12" textAnchor={i === 0 ? 'start' : i === data.length-1 ? 'end' : 'middle'}>{data[i].date.slice(5)}</text>)}
    </svg>
    <label>Inspect session <input type="range" min={0} max={data.length-1} value={index} aria-valuetext={selected.date} onChange={event => setSelectedDate(data[Number(event.target.value)].date)}/></label>
    <figcaption>{selected.date} · Open {num(selected.open)} · High {num(selected.high)} · Low {num(selected.low)} · Close {num(selected.close)} · Volume {selected.volume.toLocaleString()}</figcaption>
  </figure>;
}
const num = (value: number) => value.toLocaleString('en-US', {maximumFractionDigits: 4});