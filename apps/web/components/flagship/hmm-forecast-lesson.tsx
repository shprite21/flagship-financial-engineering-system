'use client';
import {useEffect, useState} from 'react';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {NativeSelect, NativeSelectOption} from '@/components/ui/native-select';
import {displayNumber, readJournal, saveEntry, type Attempt} from '@/lib/flagship/learning-records';

export type ForecastFit = {fit:number; last_date:string; transition:number[][]; state_labels:Record<string,string>};
export type FilteredOrigin = {date:string; fit:number; next_trend:number} & Record<string,number|string>;
export type DownsideScore = {origin_date:string; date:string; fit:number; negative_return:number;
  probability:number; baseline_probability:number; hmm_brier:number; baseline_brier:number};
const number = (x:number) => displayNumber(x, 8);

function ForecastQuestion({id, origin, fit, score}:{id:string; origin:FilteredOrigin; fit:ForecastFit; score:DownsideScore}) {
  const exercise = 'next-trend-'+origin.date;
  const namespace = 'flagship.learning.hmm.v1.'+id+'.';
  const hintKey = namespace+'hint.'+exercise;
  const exampleKey = namespace+'example.'+exercise;
  const [answer,setAnswer] = useState('');
  const [attempts,setAttempts] = useState<Attempt[]>([]);
  const [hint,setHint] = useState(false);
  const [exampleUsed,setExampleUsed] = useState(false);
  const [notice,setNotice] = useState('');
  useEffect(()=>{
    function load() {
      try {
        setAttempts(readJournal(localStorage,namespace).filter((e):e is Attempt=>e.kind==='attempt' && e.exercise===exercise));
        setHint(localStorage.getItem(hintKey)==='true');
        setExampleUsed(localStorage.getItem(exampleKey)==='true');
      } catch {setNotice('Practice history is unavailable in this browser.');}
    }
    load();
    window.addEventListener('storage',load);
    return ()=>window.removeEventListener('storage',load);
  },[namespace,exercise,hintKey,exampleKey]);
  const states = Object.entries(fit.state_labels);
  const trend = states.find(([,label])=>label==='trend');
  if (!trend || states.some(([i,label])=>!Number.isFinite(origin[label]) ||
      !Number.isFinite(fit.transition[Number(i)]?.[Number(trend[0])]))) {
    return <p>This fit has incomplete transition or filtered-state evidence.</p>;
  }
  function submit() {
    const value=Number(answer);
    if(!answer.trim() || !Number.isFinite(value) || value<0 || value>1)return;
    const entry:Attempt = {kind:'attempt',id:crypto.randomUUID(),exercise,time:new Date().toISOString(),
      answer:value,correct:Math.abs(value-origin.next_trend)<=.000050000001,hints:Number(hint)+Number(exampleUsed)};
    setAttempts(previous=>[entry,...previous]);
    try {saveEntry(localStorage,entry,namespace);} catch {setNotice('This attempt is available for this session only.');}
  }
  const latest=attempts[0];
  return <>
    <details onToggle={e=>{if(e.currentTarget.open){setExampleUsed(true);
      try {localStorage.setItem(exampleKey,'true');} catch {setNotice('Worked-example use is recorded for this session only.');}}}}>
      <summary>Work through a two-state example</summary>
      <p>Suppose today's state probabilities are 0.75 and 0.25. The probabilities of moving to state 1 are 0.90 and 0.20.
        Tomorrow's probability of state 1 is 0.75 × 0.90 + 0.25 × 0.20 = 0.725.</p>
      <p>If the downside probabilities in the two states are 0.20 and 0.70, the downside forecast is
        0.725 × 0.20 + 0.275 × 0.70 = 0.3375. A subsequent decline gives a Brier loss of (0.3375 − 1)² = 0.43890625.</p>
    </details>
    <p>The fit used observations through {fit.last_date}. At the close of {origin.date}, the filter assigned the probabilities below.</p>
    <table className="w-full text-left text-sm"><thead><tr><th>State today</th><th>Filtered probability</th><th>Transition to trend</th></tr></thead>
      <tbody>{states.map(([i,label])=><tr key={i}><th scope="row">{label.replaceAll('_',' ')}</th>
        <td>{number(Number(origin[label]))}</td><td>{number(fit.transition[Number(i)][Number(trend[0])])}</td></tr>)}</tbody></table>
    <p>What probability does this fit assign to the trend state on the next observation? Give your answer to four decimal places.</p>
    <form className="flex flex-wrap items-end gap-2" onSubmit={e=>{e.preventDefault();submit();}}>
      <label>Next trend probability<Input type="number" min="0" max="1" step="any" required value={answer} onChange={e=>setAnswer(e.target.value)}/></label>
      <Button type="submit">Check forecast</Button>
      <Button type="button" variant="outline" onClick={()=>{setHint(true);
        try {localStorage.setItem(hintKey,'true');} catch {setNotice('Hint use is recorded for this session only.');}}}>Show transition hint</Button>
    </form>
    {hint&&<p>Multiply the two probabilities in each row, then add the products.</p>}
    {latest&&<p role="status">{latest.correct?'Correct forecast.':'Recheck the contribution from each state.'}
      {' '}{latest.time} · answer {latest.answer} · {latest.hints?'in-panel guidance used':'no in-panel guidance'} · {attempts.length} recorded {attempts.length===1?'attempt':'attempts'}.</p>}
    {attempts.length>1&&<details><summary>Earlier submissions for this origin</summary>
      <ul>{attempts.slice(1).map(a=><li key={a.id}>{a.time} · {a.answer} · {a.correct?'correct':'incorrect'} · {a.hints?'in-panel guidance used':'no in-panel guidance'}</li>)}</ul></details>}
    {notice&&<p role="status">{notice}</p>}
    <details><summary>Compare the two downside forecasts</summary>
      <p>The HMM combined the next-state probabilities with each state's probability of a negative return. The baseline used the frequency of negative returns in the fit's training window.</p>
      <p>On {score.date} the equal-weight mean log return was {score.negative_return?'negative':'zero or positive'} (outcome {score.negative_return}).
        Each Brier loss is the squared difference between the forecast probability and this outcome. Smaller losses are better.</p>
      <table className="w-full text-left text-sm"><thead><tr><th>Forecast</th><th>Downside probability</th><th>Brier loss</th></tr></thead>
        <tbody><tr><th scope="row">HMM</th><td>{number(score.probability)}</td><td>{number(score.hmm_brier)}</td></tr>
          <tr><th scope="row">Training frequency</th><td>{number(score.baseline_probability)}</td><td>{number(score.baseline_brier)}</td></tr></tbody></table>
    </details>
  </>;
}

export function HmmForecastLesson({id, fits, origins, scores}:{id:string; fits:ForecastFit[]; origins:FilteredOrigin[]; scores:DownsideScore[]}) {
  const [index,setIndex]=useState(0);
  const score=scores[index];
  if(!score)return null;
  const origin=origins.find(row=>row.date===score.origin_date && row.fit===score.fit);
  const fit=fits.find(row=>row.fit===score.fit);
  const nextFit=scores.findIndex((row,i)=>i>index && row.fit!==score.fit);
  return <section aria-label="HMM forecast exercise" className="forecast-lesson space-y-3">
    <h3>Reconstruct a one-session forecast</h3>
    <div className="flex flex-wrap items-end gap-2"><label>Forecast origin<NativeSelect value={index} onChange={e=>setIndex(Number(e.target.value))}>
      {scores.map((row,i)=><NativeSelectOption key={row.origin_date} value={i}>{row.origin_date}</NativeSelectOption>)}</NativeSelect></label>
      {nextFit>=0&&<Button variant="outline" onClick={()=>setIndex(nextFit)}>Try the next fitted model</Button>}</div>
    {fit && origin && Number.isFinite(origin.next_trend)
      ? <ForecastQuestion key={origin.date} id={id} origin={origin} score={score} fit={fit}/>
      : <p>This archive has no matching origin and fitted model for this scored observation.</p>}
  </section>;
}
