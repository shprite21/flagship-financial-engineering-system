import {useEffect, useRef, useState} from 'react';
import {evidenceApi, evidenceBase} from '@/lib/flagship/evidence-api';
import {displayNumber as fmt, type Terms} from '@/lib/flagship/learning-records';
import {useEvidenceJob} from '@/lib/flagship/use-evidence-job';

const methodNames = {
  numpy: 'NumPy · plain', control: 'NumPy · antithetic + control',
  cpp: 'C++ CPU · plain', cuda: 'CUDA · plain',
};
type Method = keyof typeof methodNames;
type Workload = {method:Method; payoffs:number};
type Timing = Workload & {median_ms:number};
type Study = {
  configuration:Terms & {seed:number; repeats:number; target_rmse:number};
  results:{'Monte Carlo':{reference:number; summary:(Workload & {rmse:number; mean_se:number; target_met:boolean})[]}};
  native:{device:string|null}|null;
  measurements:{summary:Timing[]; fastest_meeting_target:Timing|null; native_batch_ms:number|null; engine_batch_ms:number};
};

export function McPricingBenchmark({terms}:{terms:Terms}) {
  const [backend, setBackend] = useState('numpy');
  const [budgets, setBudgets] = useState('10000,100000');
  const [repeats, setRepeats] = useState('5'), [seed, setSeed] = useState('42');
  const [target, setTarget] = useState('0.01'), [jobId, setJobId] = useState('');
  const [submitting, setSubmitting] = useState(false), [failure, setFailure] = useState('');
  const [revision, setRevision] = useState(0), [cancelling, setCancelling] = useState(false);
  const start = useRef(0), [displayMs, setDisplayMs] = useState<number|null>(null);
  const job = useEvidenceJob<Study>(jobId, 'mc-pricing-benchmark', revision);
  const result = job.result?.artifact, data = result?.results['Monte Carlo'];
  const measured = result?.measurements, winner = measured?.fastest_meeting_target;
  const busy = submitting || (!!jobId && !job.error && !job.result);
  useEffect(() => {
    if (job.result && start.current) setDisplayMs(performance.now() - start.current);
  }, [job.result]);

  async function submit() {
    setFailure('');
    const counts = budgets.split(',').map(value => value.trim());
    if (counts.some(value => !/^\d+$/.test(value))) {
      setFailure('Enter increasing whole payoff counts separated by commas.');
      return;
    }
    setSubmitting(true);
    setCancelling(false);
    start.current = performance.now();
    try {
      const job = await evidenceApi<{id:string}>('/actions/mc-pricing-benchmark', {
        ...terms, backend, budgets:counts.map(Number), repeats:Number(repeats), seed:Number(seed), target_rmse:Number(target),
      });
      setDisplayMs(null);
      setJobId(job.id);
    } catch (e) {setFailure(e instanceof Error ? e.message : 'Unable to submit benchmark.');}
    finally {setSubmitting(false);}
  }
  async function cancel() {
    setCancelling(true);
    try {await evidenceApi('/actions/cancel', {id:jobId});}
    catch (e) {setFailure(e instanceof Error ? e.message : 'Unable to cancel benchmark.'); setCancelling(false);}
  }

  return <section className="learn-panel"><details><summary>Benchmark Monte Carlo pricing</summary>
    <h2>Time to a target pricing error</h2>
    <p>Price a European call using the displayed contract. Repeat at several payoff budgets and compare the estimates with Black–Scholes across seeds.</p>
    <form onSubmit={e => {e.preventDefault(); void submit();}}><fieldset className="method-controls" disabled={busy}>
      <label>Benchmark backends<select value={backend} onChange={e => setBackend(e.target.value)}>
        <option value="numpy">NumPy</option><option value="cpu">NumPy + C++ CPU</option>
        <option value="cuda">NumPy + CUDA</option><option value="both">NumPy + C++ CPU + CUDA</option>
      </select></label>
      <label>Payoff budgets<input required value={budgets} onChange={e => setBudgets(e.target.value)}/></label>
      <label>Trials per budget<input type="number" min="2" max="30" required value={repeats} onChange={e => setRepeats(e.target.value)}/></label>
      <label>First trial seed<input type="number" min="0" max="4294967295" required value={seed} onChange={e => setSeed(e.target.value)}/></label>
      <label>Target RMSE per share<input type="number" min="0" step="any" required value={target} onChange={e => setTarget(e.target.value)}/></label>
      <button type="submit" className="learn-primary">Run live benchmark</button>
    </fieldset></form>
    <p>All selected backends run plain Monte Carlo. Eligible budgets also run the FES control variate, including 1,024 pilot pairs. Use up to four increasing budgets. Native selections require a local worker.</p>
    <p role="status">{submitting ? 'Submitting benchmark' : job.status}</p>
    {busy && !submitting && <button className="learn-link" disabled={cancelling} onClick={() => void cancel()}>{cancelling ? 'Cancellation requested' : 'Cancel benchmark'}</button>}
    {(failure || job.error) && <p role="alert" className="learn-error">{failure || job.error}
      {job.error && <button className="learn-link" onClick={() => setRevision(v => v+1)}>Read benchmark job again</button>}</p>}
    {result && data && measured && <><h3>Measured benchmark result</h3>
      <p>Frozen European call · S {result.configuration.spot} · K {result.configuration.strike} · τ {result.configuration.maturity_years} years · r {fmt(100*result.configuration.rate)}% · σ {fmt(100*result.configuration.volatility)}%. Analytical price {fmt(data.reference,6)} · {result.configuration.repeats} trials from seed {result.configuration.seed}.</p>
      {result.native?.device && <p>Measured device · {result.native.device}</p>}
      <p>{winner ? methodNames[winner.method]+' had the shortest median pricing time among the tested workloads meeting the target ('+winner.payoffs.toLocaleString()+' payoffs, '+fmt(winner.median_ms,3)+' ms).' : 'No tested workload met the target.'} Target RMSE {fmt(result.configuration.target_rmse,6)} per share.</p>
      <div className="learn-grid-scroll" tabIndex={0} role="region" aria-label="Benchmark measurements"><table className="scientific-grid">
        <caption className="sr-only">Live pricing accuracy and warm timing</caption>
        <thead><tr>{['Estimator','Payoffs','RMSE','Mean SE','Median ms','Target'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{data.summary.map(row => {
          const timing = measured.summary.find(t => t.method === row.method && t.payoffs === row.payoffs);
          return <tr key={row.method+row.payoffs}><th scope="row">{methodNames[row.method]}</th><td>{row.payoffs.toLocaleString()}</td>
            <td>{fmt(row.rmse,6)}</td><td>{fmt(row.mean_se,6)}</td><td>{fmt(timing?.median_ms ?? null,3)}</td><td>{row.target_met ? 'Met' : 'Missed'}</td></tr>;
        })}</tbody></table></div>
      <p>RMSE measures error across trials. Mean SE averages each trial’s estimated sampling uncertainty. Timing medians exclude warmup. The result export includes individual seeds, independent sample counts and timing observations.</p>
      <p>Engine batch {fmt(measured.engine_batch_ms,1)} ms{measured.native_batch_ms !== null && ' · Native process including startup and warmup '+fmt(measured.native_batch_ms,1)+' ms'}{displayMs !== null && ' · Submission to display including polling '+fmt(displayMs,0)+' ms'}.</p>
      <a className="learn-link" href={evidenceBase+'/artifacts/quant_result/'+job.result!.id+'/export'}>Download benchmark result</a>
    </>}
    <details><summary>Archived CUDA assignment · 29 October 2026</summary>
      <p>On the RTX 5070 Laptop GPU, the original one-year at-the-money call study measured 0.726 ms median GPU pricing time and 1.964 ms single-thread C++ time at 100,000 payoffs. The 30-trial GPU RMSE was 0.03893 per share. Archived terms were S = K = 100, r = 5% and σ = 20%.</p>
    </details>
  </details></section>;
}
