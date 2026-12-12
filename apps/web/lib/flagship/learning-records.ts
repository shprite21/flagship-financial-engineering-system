import type reference from './replication-reference.json';

export type Terms = typeof reference.configuration;
export type CurveRow = typeof reference.results.Replication.curve[number];
export type PayoffRow = typeof reference.results.Replication.payoffs[number];
type ReferenceMetrics = typeof reference.results.Replication.metrics;
type NullableGreek = 'call_delta'|'put_delta'|'delta_residual'|'fd_call_delta'|'fd_error';
export type Diagnostics = Omit<ReferenceMetrics, NullableGreek> & Record<NullableGreek, number|null>;
export type Experiment = {
  configuration: Terms;
  results: {Replication: {metrics: Diagnostics; curve: CurveRow[]; payoffs: PayoffRow[]}};
  limitations: string[];
  code?: { source_hashes: Record<string,string> };
  source_files?: Record<string,string>;
  source_hashes?: Record<string,string>;
};
export type JournalRun = {kind:'run'; id:string; time:string; prediction:string; terms:Terms};
export type Attempt = {kind:'attempt'; id:string; time:string; exercise:string; answer:number; correct:boolean; hints:number};
export type Reflection = {kind:'reflection'; id:string; time:string; job:string; text:string};
export type Implementation = {kind:'implementation'; id:string; time:string; exercise:'expiry-replication-v1'; submission:string; correct:boolean};
export type Entry = JournalRun | Attempt | Reflection | Implementation;
const prefix = 'flagship.learning.parity.v1.';
const number = (v:unknown) => typeof v === 'number' && Number.isFinite(v);

export function readJournal(storage: Storage, namespace = prefix): Entry[] {
  const rows: Entry[] = [];
  for(let i=0; i<storage.length; i++) {
    const key = storage.key(i);
    if(!key?.startsWith(namespace)) continue;
    try {
      const e = JSON.parse(storage.getItem(key) || 'null');
      if(!e || key !== namespace+e.id || typeof e.time !== 'string' || !Number.isFinite(Date.parse(e.time))) continue;
      if(e.kind==='attempt' && typeof e.exercise==='string' && number(e.answer) && typeof e.correct==='boolean' && number(e.hints)
        || e.kind==='implementation' && e.exercise==='expiry-replication-v1' && typeof e.submission==='string' && typeof e.correct==='boolean'
        || e.kind==='reflection' && typeof e.job==='string' && typeof e.text==='string'
        || e.kind==='run' && /^[a-f0-9]{64}$/.test(e.id) && typeof e.prediction==='string' &&
           ['spot','strike','maturity_years','volatility','rate'].every(k=>number(e.terms?.[k]))) rows.push(e);
    } catch { /* Ignore an unreadable entry while retaining the rest of the journal. */ }
  }
  return rows.sort((a,b)=>b.time.localeCompare(a.time));
}
export function saveEntry(storage:Storage, entry:Entry, namespace = prefix) {
  storage.setItem(namespace+entry.id, JSON.stringify(entry));
}
export function displayNumber(value:number|null, digits=4) {
  if (value===null) return 'Undefined';
  if (value!==0 && Math.abs(value)<10**-digits) return value.toExponential(2);
  return value.toLocaleString('en-US',{maximumFractionDigits:digits});
}

