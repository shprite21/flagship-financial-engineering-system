'use client';
import {useState} from 'react';
import {application, assumptions, concepts, derivation, exercises, levels, references, symbols} from '@/lib/flagship/replication-curriculum';
import {ImplementationExercise} from './implementation-exercise';
import type {Attempt, Entry} from '@/lib/flagship/learning-records';

export function Theory({initialConcept}:{initialConcept:string}) {
  const [concept,setConcept]=useState(initialConcept);
  const [depth,setDepth]=useState(0);
  const selected=concepts.find(c=>c.id===concept) || concepts[3];
  return <div className="learn-two">
    <section className="learn-panel"><div className="learn-kicker">Prerequisite graph</div><h2>Path to replication</h2>
      <nav className="learn-path" aria-label="Mathematical concepts">{concepts.map(c=>
        <button key={c.id} aria-pressed={selected.id===c.id} onClick={()=>setConcept(c.id)}>{c.title}
          <small>{c.prerequisites.length ? 'Builds on '+c.prerequisites.map(id=>concepts.find(n=>n.id===id)?.title).join(' + ') : 'Foundation'}</small></button>)}</nav>
      <h3>{selected.title}</h3><p>{selected.summary}</p>
      <h3>Notation</h3><dl className="symbol-list">{symbols.map(s=><div key={s.symbol}><dt>{s.symbol}</dt><dd>{s.meaning}</dd></div>)}</dl>
    </section>
    <section className="learn-panel"><div className="learn-kicker">Derivation</div><h2>From payoffs to prices</h2>
      <div className="learn-segments depth">{levels.map((level,i)=><button key={level.id} aria-pressed={depth===i} onClick={()=>setDepth(i)}>{level.title}</button>)}</div>
      <p>{levels[depth].text}</p>
      {derivation.map((step,i)=><details className="learn-details" key={step.id} open={i===0 || undefined}>
        <summary>{step.title}</summary><small>{step.kind}</small><p>{step.body}</p>
        <div className="learn-math" dangerouslySetInnerHTML={{__html:step.equation.mathml}}/></details>)}
      <h3>Assumptions</h3><ul>{assumptions.map(a=><li key={a}>{a}</li>)}</ul><h3>Checking a book</h3><p>{application}</p>
      <h3>Further reading</h3>{references.map(r=><a key={r.url} className="learn-link" href={r.url} target="_blank" rel="noreferrer">{r.title}</a>)}
    </section>
  </div>;
}

export function Practice({entries,record,review}:{entries:Entry[];record:(e:Entry)=>void;review:(concept:string)=>void}) {
  const [selected,setSelected]=useState(0), [answer,setAnswer]=useState(''),[hints,setHints]=useState(0);
  const [feedback,setFeedback]=useState<Attempt|null>(null);
  const ex=exercises[selected];
  const attempts=entries.filter((e):e is Attempt=>e.kind==='attempt'&&exercises.some(ex=>ex.id===e.exercise));
  const latest=attempts.find(a=>a.exercise===ex.id);
  const revisit=latest && new Date(Date.parse(latest.time)+(latest.correct && !latest.hints ? 7 : 1)*86400000).toISOString().slice(0,10);
  return <><div className="learn-two"><section className="learn-panel"><div className="learn-kicker">Practice set</div>
    <h2>Test your derivation</h2><div className="learn-path">{exercises.map((e,i)=><button key={e.id} aria-pressed={selected===i} onClick={()=>{
      setSelected(i);setAnswer('');setHints(0);setFeedback(null);
    }}>{concepts.find(c=>c.id===e.prerequisite)?.title}<small>{attempts.filter(a=>a.exercise===e.id).length} recorded attempts</small></button>)}</div>
    {latest&&<><h3>Recall practice</h3><p>Revisit this exercise on {revisit} UTC. {latest.correct&&!latest.hints?'An unassisted correct answer schedules a seven-day recall check.':'An incorrect or assisted answer schedules a next-day check.'}</p></>}</section>
    <section className="learn-panel"><div className="learn-kicker">Numerical assessment</div><h2>{ex.prompt}</h2>
    <form onSubmit={e=>{e.preventDefault();if(!answer.trim()||!Number.isFinite(Number(answer))) return;
      const result:Attempt={kind:'attempt',id:crypto.randomUUID(),time:new Date().toISOString(),exercise:ex.id,
        answer:Number(answer),correct:Math.abs(Number(answer)-ex.answer)<=ex.tolerance,hints};
      record(result);setFeedback(result);
    }}><label>Your answer · {ex.unit}<input type="number" required step="any" value={answer} onChange={e=>{setAnswer(e.target.value);setFeedback(null);}}/></label>
      <button className="learn-primary" disabled={!!feedback}>Check answer</button></form>
      {hints<ex.hints.length&&<button className="learn-link" onClick={()=>setHints(hints+1)}>Show a hint</button>}
      {ex.hints.slice(0,hints).map(h=><p key={h}>{h}</p>)}
      {feedback&&<div role="status" className="learn-feedback"><strong>{feedback.correct?'Correct':'Review the cash flows'}</strong><p>{feedback.correct?ex.explanation:'Trace the cost or payoff of each leg, then try again.'}</p>
        <button className="learn-link" onClick={()=>review(ex.prerequisite)}>Review {concepts.find(c=>c.id===ex.prerequisite)?.title.toLowerCase()}</button></div>}
      <h3>Attempt history</h3>{!attempts.length?<p>Your submitted answers will appear here with their dates and hint counts.</p>:
      <div className="learn-grid-scroll"><table><thead><tr><th>Date (UTC)</th><th>Exercise</th><th>Answer</th><th>Result</th><th>Hints</th></tr></thead>
      <tbody>{attempts.map(a=><tr key={a.id}><td>{a.time.slice(0,10)}</td><th scope="row">{concepts.find(c=>c.id===exercises.find(e=>e.id===a.exercise)?.prerequisite)?.title||a.exercise}</th><td>{a.answer}</td><td>{a.correct?'Correct':'Revisit'}</td><td>{a.hints}</td></tr>)}</tbody></table></div>}
    </section></div><ImplementationExercise entries={entries} record={record}/></>;
}

