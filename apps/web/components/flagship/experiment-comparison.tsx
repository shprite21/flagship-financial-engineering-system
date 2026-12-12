import type {Experiment, JournalRun, Reflection} from '@/lib/flagship/learning-records';
import {displayNumber} from '@/lib/flagship/learning-records';
import reference from '@/lib/flagship/replication-reference.json';

const measures = [['Call premium','call'],['Put premium','put'],['Forward value','forward_value'],['Call + bond','call_bond'],['Share + put','put_share'],['Parity residual','residual']] as const;

export function ExperimentComparison({study,run,artifactId,notes}:{study:Experiment;run:JournalRun;artifactId:string;notes:Reflection[]}) {
  const result=study.results.Replication.metrics, baseline=reference.results.Replication.metrics;
  const terms=(c:Experiment['configuration'])=>'S = '+c.spot+', K = '+c.strike+', τ = '+c.maturity_years+' y, r = '+displayNumber(100*c.rate)+'%, σ = '+displayNumber(100*c.volatility)+'%';
  function exportReport(){
    const lines=['# Put–call parity experiment',run.time,'','## Research question',
      'Do the call plus discounted strike and the protective put have the same theoretical cost?',
      '','## Prediction',run.prediction||'No prediction recorded.','','## Contract terms',
      'Reference · '+terms(reference.configuration),'Saved run · '+terms(study.configuration),'','## Results per share',
      '| Measure | Reference | Saved run |','| --- | ---: | ---: |',
      ...measures.map(([label,key])=>'| '+label+' | '+baseline[key]+' | '+result[key]+' |'),
      '','## Validation','Call delta by centered difference: '+result.fd_call_delta+'; analytical delta: '+result.call_delta+'.',
      'Absolute parity tolerance: '+result.tolerance+'.','','## Observations',...notes.map(n=>n.text),
      '','## Assumptions and limitations',...study.limitations,'','## Reproduction','Deterministic scenario; no market observations or random generator.',
      'Artifact ID: '+artifactId,'Download the engine result and run `python -m qresearch.replay result.json` from apps/engine with its locked environment.'];
    const url=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/markdown'}));
    const a=document.createElement('a');a.href=url;a.download='parity-'+artifactId.slice(0,12)+'.md';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <section className="learn-panel"><div className="learn-panel-head"><h2>Compare with the reference</h2>
    <button className="learn-secondary" onClick={exportReport}>Download study report</button></div>
    <p>Reference · {terms(reference.configuration)}<br/>Saved run · {terms(study.configuration)}</p>
    <div className="learn-grid-scroll"><table><thead><tr><th>Measure</th><th>Reference</th><th>Saved run</th><th>Difference</th></tr></thead>
      <tbody>{measures.map(([label,key])=><tr key={key}><th scope="row">{label}</th><td>{displayNumber(baseline[key],6)}</td><td>{displayNumber(result[key],6)}</td><td>{displayNumber(result[key]-baseline[key],6)}</td></tr>)}</tbody></table></div>
  </section>;
}

