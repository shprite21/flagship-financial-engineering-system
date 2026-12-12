'use client';
import {useEffect, useState} from 'react';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {NativeSelect as Select, NativeSelectOption as Option} from '@/components/ui/native-select';

export type MacroDecision = {
  date:string; cutoff:string; status:string; risky_weight:number;
  latest_period?:string; latest_vintage?:string; latest_value?:number|null;
  preceding_period?:string; preceding_vintage?:string; preceding_value?:number|null;
  first_numeric_vintage?:string; release_age_days?:number; period_age_days?:number;
};
type Terms = {risk_on:number; defensive:number; change_threshold:number; max_release_age:number};
type Attempt = {date:string; time:string; percent:number; correct:boolean; hint:boolean};

export function MacroDecisionInspector({id, rows, terms}:{id:string; rows:MacroDecision[]; terms:Terms}) {
  const [index,setIndex]=useState(0), [answer,setAnswer]=useState(''), [hint,setHint]=useState(false);
  const [attempts,setAttempts]=useState<Attempt[]>([]), [notice,setNotice]=useState('');
  const [hintDates,setHintDates]=useState<string[]>([]);
  const prefix='flagship.learning.macro-weight.v1.'+id+'.';
  useEffect(()=>{
    try {
      const saved:Attempt[]=[];
      const assisted:string[]=[];
      for(let i=0;i<localStorage.length;i++){
        const key=localStorage.key(i);
        if(!key?.startsWith(prefix))continue;
        if(key.startsWith(prefix+'hint.')){assisted.push(key.slice((prefix+'hint.').length));continue;}
        try {
          const a=JSON.parse(localStorage.getItem(key) || 'null');
          if(a && typeof a.date==='string' && Number.isFinite(Date.parse(a.time)) && Number.isFinite(a.percent)
              && typeof a.correct==='boolean' && typeof a.hint==='boolean')saved.push(a);
        } catch { /* Other attempts can still be read. */ }
      }
      setAttempts(saved.sort((a,b)=>a.time.localeCompare(b.time)));
      setHintDates(assisted);
    } catch { setNotice('Practice history is unavailable in this browser.'); }
  },[prefix]);
  const row=rows[index];
  if(!row)return null;
  const prior=attempts.filter(a=>a.date===row.date);
  const latest=prior.at(-1);
  const observations=[
    {label:'Preceding period', period:row.preceding_period, value:row.preceding_value, vintage:row.preceding_vintage},
    {label:'Latest period', period:row.latest_period, value:row.latest_value, vintage:row.latest_vintage},
  ];
  const percent=(value:number)=>(100*value).toLocaleString(undefined,{maximumFractionDigits:6})+'%';
  function showHint() {
    setHint(true);
    setHintDates(old=>old.includes(row.date)?old:[...old,row.date]);
    try {localStorage.setItem(prefix+'hint.'+row.date,'true');}
    catch {setNotice('Hint history is available for this session only.');}
  }
  function submit() {
    const value=Number(answer);
    if(!answer.trim() || !Number.isFinite(value) || value<0 || value>100)return;
    const attempt={date:row.date,time:new Date().toISOString(),percent:value,
      correct:Math.abs(value-100*row.risky_weight)<1e-6,hint:hintDates.includes(row.date)||prior.some(a=>a.hint)||hint};
    setAttempts(old=>[...old,attempt]);
    try { localStorage.setItem(prefix+crypto.randomUUID(),JSON.stringify(attempt)); setNotice(''); }
    catch { setNotice('This attempt is available for this session only.'); }
  }
  return <section aria-label="Decision inspector" className="space-y-3">
    <h3>Decision inspector</h3>
    <label>Decision bar<Select value={index} onChange={e=>{setIndex(Number(e.target.value));setAnswer('');setHint(false);}}>
      {rows.map((r,i)=><Option key={r.date} value={i}>{r.date}</Option>)}</Select></label>
    <p>At 00:00 UTC on {row.date}, the last completed Chicago day was <strong>{row.cutoff}</strong>.</p>
    <div className="flagship-fields">
      {observations.map(observation=><div key={observation.label}>
        <strong>{observation.label}</strong>
        <p>{observation.period??'Unavailable'} · value {observation.value??'unavailable'}</p>
        <p>Vintage {observation.vintage??'unavailable'}</p>
      </div>)}
    </div>
    {row.first_numeric_vintage&&<p>The latest period first had a numeric release on {row.first_numeric_vintage}.
      At the cutoff, {row.release_age_days} days had elapsed since that release and {row.period_age_days} days since month end.</p>}
    <p>Use {percent(terms.defensive)} exposure when the latest eligible change exceeds {terms.change_threshold}.
      Use {percent(terms.risk_on)} otherwise. The age limit is {terms.max_release_age} calendar days.</p>
    <form onSubmit={e=>{e.preventDefault();submit();}} className="flex flex-wrap items-end gap-2">
      <label>Target risky exposure (%)<Input type="number" step="any" min="0" max="100" required value={answer} onChange={e=>setAnswer(e.target.value)}/></label>
      <Button type="submit">Check my allocation</Button><Button type="button" variant="outline" onClick={showHint}>Show eligibility hint</Button>
    </form>
    {hint&&<p>Engine eligibility for this bar: {row.status.replaceAll('_',' ')}.</p>}
    {latest&&<p role="status">{latest.correct?'Correct allocation.':'Review the two vintages and the fallback rule.'} Submitted {latest.percent}% · {latest.time} · {latest.hint?'hint used':'no in-panel hint'} · {prior.length} attempt{prior.length===1?'':'s'}.</p>}
    {notice&&<p role="status">{notice}</p>}
    <details><summary>Timing and allocation rule</summary><p>Compare values for two consecutive completed months in the information set. Measure age from both the last month end and its first archived numeric vintage. A later revision changes the value while the original release keeps aging. A missing or stale input receives the constant policy’s weight. Both accounts size whole shares at this close for execution at the next observed close.</p></details>
  </section>;
}
