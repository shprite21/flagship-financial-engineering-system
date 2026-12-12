'use client';
import {useEffect,useState} from 'react';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';

type Month = {month:number; failures:number; point_in_time_eligible:number};
type Attempt = {time:string; percent:number; correct:boolean; hint:boolean};

export function SurvivorshipExercise({id, month}:{id:string; month:Month}) {
  const [answer,setAnswer]=useState(''), [hint,setHint]=useState(false);
  const [attempts,setAttempts]=useState<Attempt[]>([]),[notice,setNotice]=useState('');
  const prefix='flagship.learning.survivorship.v1.'+id+'.';
  useEffect(()=>{
    try {
      const saved:Attempt[]=[];
      for(let i=0;i<localStorage.length;i++){
        const key=localStorage.key(i);
        if(!key?.startsWith(prefix+'attempt.'))continue;
        const row=JSON.parse(localStorage.getItem(key)||'null');
        if(row&&Number.isFinite(Date.parse(row.time))&&Number.isFinite(row.percent)
          &&typeof row.correct==='boolean'&&typeof row.hint==='boolean')saved.push(row);
      }
      setAttempts(saved.sort((a,b)=>a.time.localeCompare(b.time)));
      setHint(localStorage.getItem(prefix+'hint')==='true');
    } catch {setNotice('Practice history is unavailable in this browser.');}
  },[prefix]);
  function submit(){
    const percent=Number(answer);
    if(!answer.trim()||!Number.isFinite(percent)||percent<0||percent>100)return;
    const entry={time:new Date().toISOString(),percent,hint,
      correct:Math.abs(percent-100*month.failures/month.point_in_time_eligible)<=.005000001};
    setAttempts(prior=>[...prior,entry]);
    try{localStorage.setItem(prefix+'attempt.'+crypto.randomUUID(),JSON.stringify(entry));}
    catch{setNotice('This attempt is available for this session only.');}
  }
  const latest=attempts.at(-1);
  return <section aria-label="Delisting loss exercise" className="space-y-2">
    <h3>Reconstruct the first month</h3>
    <p>The first seed starts this month with {month.point_in_time_eligible} equally weighted issuers.
      {' '}{month.failures} lose their entire value. What percentage of opening wealth do those losses consume?</p>
    <form className="flex flex-wrap items-end gap-2" onSubmit={e=>{e.preventDefault();submit();}}>
      <label>Delisting loss (%)<Input type="number" min="0" max="100" step="any" required
        value={answer} onChange={e=>setAnswer(e.target.value)}/></label>
      <Button type="submit">Check my calculation</Button>
      <Button type="button" variant="outline" onClick={()=>{setHint(true);
        try{localStorage.setItem(prefix+'hint','true');}catch{setNotice('Hint use is recorded for this session only.');}}}>Show hint</Button>
    </form>
    {hint&&<p>Divide the number of failures by the number of issuers held before the shock, then multiply by 100.</p>}
    {latest&&<p role="status">{latest.correct?'Correct.':'Check the opening weights.'} Submitted {latest.percent}% · {latest.time}
      {' · '}{latest.hint?'hint used':'no in-panel hint'} · {attempts.length} recorded {attempts.length===1?'attempt':'attempts'}.</p>}
    {notice&&<p role="status">{notice}</p>}
    <details><summary>Why conditioning changes the result</summary><p>The universe mean equals the survivor mean
      multiplied by the probability of survival, plus the failure mean multiplied by the probability of failure.
      Retrospective selection removes the failure term. The final index also selects on accumulated gains.
      Compare the distortions across seeds and rerun with zero failure probability to isolate that second effect.</p></details>
  </section>;
}
