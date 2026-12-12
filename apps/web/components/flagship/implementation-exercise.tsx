import {useState} from 'react';
import reference from '@/lib/flagship/replication-reference.json';
import type {Entry,Implementation} from '@/lib/flagship/learning-records';
import {implementationExercise} from '@/lib/flagship/replication-curriculum';

export function ImplementationExercise({entries,record}:{entries:Entry[];record:(e:Entry)=>void}){
  const [submission,setSubmission]=useState(''),[message,setMessage]=useState('');
  const rows=reference.results.Replication.payoffs;
  const history=entries.filter((e):e is Implementation=>e.kind==='implementation');
  function check(){
    const lines=submission.trim().split(/\r?\n/).map(s=>s.split(',').map(x=>x.trim()));
    const bySpot=new Map<number,number[]>();
    for (const line of lines) {
      const values=line.map(Number);
      if(line.length!==3||line.some(x=>!x)||!values.every(Number.isFinite)||bySpot.has(values[0])){
        setMessage('Use one row per spot with three distinct columns of finite numbers. Omit the header.');return;
      }
      bySpot.set(values[0],values.slice(1));
    }
    if(bySpot.size!==rows.length||rows.some(row=>!bySpot.has(row.spot))){setMessage('Include every listed test spot exactly once.');return;}
    const mismatches=rows.filter(row=>{const [a,b]=bySpot.get(row.spot)!;
      return Math.abs(a-row.call_bond)>1e-8 || Math.abs(b-row.put_share)>1e-8;});
    record({kind:'implementation',exercise:'expiry-replication-v1',id:crypto.randomUUID(),time:new Date().toISOString(),submission,correct:!mismatches.length});
    setMessage(mismatches.length?'Check both portfolios at spot '+mismatches.map(row=>row.spot).join(', ')+'.':'Both submitted portfolios match the independent expiry ledger at every test spot.');
  }
  return <section className="learn-panel"><div className="learn-kicker">Implementation exercise</div><h2>Reproduce the expiry ledger</h2>
    <p>{implementationExercise}</p><p>Set K = {reference.configuration.strike}. Evaluate your implementation at spots {rows.map(r=>r.spot).join(', ')}.</p>
    <label>Your program output · spot, call + cash, share + put<textarea value={submission} maxLength={2500} rows={5} spellCheck={false}
      onChange={e=>{setSubmission(e.target.value);setMessage('');}} placeholder="One comma-separated row per spot"/></label>
    <button className="learn-secondary" disabled={!submission.trim()||!!message} onClick={check}>Check implementation output</button>
    <p aria-live="polite">{message}</p>
    {history.length>0&&<details className="learn-details"><summary>Submitted ledgers ({history.length})</summary>
      {history.map(h=><div key={h.id}><p>{h.time.slice(0,10)} UTC · {h.correct?'Matched all test spots':'Discrepancy found'}</p><pre>{h.submission}</pre></div>)}</details>}
  </section>;
}

