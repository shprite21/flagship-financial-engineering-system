'use client';
import {useState} from 'react';
import {CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {comparisonColor} from '@/lib/performance-colors';
import {ScientificGrid} from './scientific-grid';
import {displayNumber, type Experiment} from '@/lib/flagship/learning-records';

const modes = {
  'Premiums': [['call','Call'],['put','Put'],['forward_value','Forward value']],
  'At expiry': [['call','Call payoff'],['put','Put payoff'],['call_bond','Call + cash'],['put_share','Share + put']],
} as const;

export function ReplicationPlot({study}:{study:Experiment}) {
  const [mode,setMode] = useState<keyof typeof modes>('Premiums');
  const data = study.results.Replication;
  const rows = mode==='Premiums' ? data.curve : data.payoffs;
  const series = modes[mode];
  return <section className="learn-panel plot-panel" aria-label="Replication chart">
    <div className="learn-panel-head"><div><div className="learn-kicker">Scenario analysis</div>
      <h2>{mode==='Premiums'?'Value across spot prices':'Payoffs at expiry'}</h2></div>
      <div className="learn-segments">{(Object.keys(modes) as (keyof typeof modes)[]).map(key=>
        <button key={key} aria-pressed={mode===key} onClick={()=>setMode(key)}>{key}</button>)}</div></div>
    <p className="plot-unit">Currency per share</p>
    <ResponsiveContainer width="100%" height={235} minWidth={0}>
      <LineChart accessibilityLayer data={rows} margin={{top:8,right:18,bottom:2,left:0}}>
        <CartesianGrid stroke="#273442" strokeDasharray="3 5" vertical={false}/>
        <XAxis dataKey="spot" type="number" domain={['dataMin','dataMax']} tick={{fill:'#aab9ca',fontSize:12}} tickLine={false} minTickGap={22} tickFormatter={v=>displayNumber(v,2)}/>
        <YAxis width={60} tick={{fill:'#aab9ca',fontSize:12}} tickLine={false} axisLine={false} tickFormatter={v=>displayNumber(v,2)}/>
        <ReferenceLine y={0} stroke="#697586"/>
        <Tooltip labelFormatter={v=>'Spot '+displayNumber(Number(v))} formatter={v=>displayNumber(Number(v))}
          contentStyle={{background:'#111c28',border:'1px solid #35485c',borderRadius:6}}/>
        {series.map(([key,label],i)=><Line key={key} dataKey={key} name={label} stroke={comparisonColor(i)}
          strokeWidth={2.4} strokeDasharray={key==='put_share'?'5 5':undefined} dot={false} isAnimationActive={false}/>)}
      </LineChart>
    </ResponsiveContainer>
    <div className="learn-axis">{mode==='Premiums'?'Underlying spot price':'Underlying spot price at expiry'}</div>
    <div className="learn-legend">{series.map(([key,label],i)=><span key={key}><i style={{background:comparisonColor(i)}}/>{label}</span>)}</div>
    {mode==='At expiry'&&<p className="learn-note">The two portfolio curves coincide at every expiry price.</p>}
    <details className="learn-details"><summary>Inspect {rows.length} chart observations</summary>
      <ScientificGrid key={mode} rows={rows} columns={[[ 'spot','Spot' ],...series]}
        caption={mode+' in currency per share'} filename={mode==='Premiums'?'option-values.csv':'expiry-payoffs.csv'}/>
    </details>
  </section>;
}

