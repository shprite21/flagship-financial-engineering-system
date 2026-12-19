'use client';

import { useState } from 'react';
import { performanceTone } from '@/lib/performance-colors';

// Only the published synthetic excerpt is accepted. The private registry is never served.
const sha = '8d8e5f328939e49b564bdb905fb676c33d252eeb24a75b2665fe8d0daf3d3ad4';
const asset = '/persistence-' + sha.slice(0, 8) + '.json';
const phases: Record<number, string> = {
  147: 'Signal warm-up', 148: 'First signal', 169: 'Risk warm-up', 170: 'First target',
  171: 'First opening fills', 178: 'Before split', 179: 'Split', 188: 'Before bonus',
  189: 'Bonus locked', 192: 'Dividend due', 195: 'Dividend paid', 235: 'Last close',
};

type Instrument = {
  symbol: string; positives: number | null; cumulative: number | null; base: number | null;
  target: number; units: number; locked: number;
  opening_fill: { side: string; units: number; price: number; fee: number } | null;
  next_order: { side: string; quantity: number } | null;
};
type Case = {
  proof: { sessions: number; fills: number; target_cells: number };
  commission_bps: number; slippage_bps: number;
  rows: {
    step: number; decision_at: string; risk: number | null; scale: number; target_cash: number;
    nav: number; settled: number; unsettled: number; receivables: number; instruments: Instrument[];
  }[];
};
type Report = {
  classification: 'synthetic-only'; execution: 'disabled'; protocol: string;
  run_id: string; recording: string; engine: string; cases: { ordinary: Case; triple: Case };
};
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });
const pct = (x: number | null) => x === null ? 'Unavailable' : (x * 100).toFixed(2) + '%';
const control = 'mt-1 block w-full min-w-0 rounded border bg-background p-2';

function Inspect({ report, bytes }: {report: Report; bytes: ArrayBuffer}) {
  const [stress, setStress] = useState(false);
  const [step, setStep] = useState(170);
  const [index, setIndex] = useState(0);
  const selected = stress ? report.cases.triple : report.cases.ordinary;
  const row = selected.rows.find(r => r.step === step)!;
  const name = row.instruments[index];
  const fill = name.opening_fill;
  const order = name.next_order;
  function download() {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([bytes], { type: 'application/json' }));
    link.download = 'synthetic-persistence-' + report.run_id.slice(0, 12) + '.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  return <div className="space-y-3 text-sm">
    <div className="grid gap-3 md:grid-cols-3">
      <label className="min-w-0">Synthetic session
        <select value={step} onChange={e => setStep(Number(e.target.value))} className={control}>
          {selected.rows.map(r => <option key={r.step} value={r.step}>{r.step} · {phases[r.step]}</option>)}
        </select>
      </label>
      <label className="min-w-0">Instrument
        <select value={index} onChange={e => setIndex(Number(e.target.value))} className={control}>
          {row.instruments.map((item, i) => <option key={item.symbol} value={i}>{item.symbol}</option>)}
        </select>
      </label>
      <label className="min-w-0">Commission + slippage
        <select value={stress ? 'triple' : 'ordinary'} onChange={e => setStress(e.target.value === 'triple')} className={control}>
          {Object.entries(report.cases).map(([id, c]) => <option key={id} value={id}>
            {id === 'triple' ? 'Triple' : 'Ordinary'} · {c.commission_bps} + {c.slippage_bps} bp
          </option>)}
        </select>
      </label>
    </div>
    <div aria-live="polite" className="space-y-3">
      <p>Decision received {row.decision_at.slice(0, 19).replace('T', ' ')} UTC · Fictional calendar</p>
      <dl className="grid grid-cols-2 gap-3 border-y py-3 tabular-nums lg:grid-cols-4">
        <div><dt>Positive blocks</dt><dd>{name.positives === null ? 'Unavailable' : name.positives + ' of 6'}</dd></div>
        <div><dt>Six-block return</dt><dd className={performanceTone('return', name.cumulative)}>{pct(name.cumulative)}</dd></div>
        <div><dt>Capped weight</dt><dd>{pct(name.base)}</dd></div>
        <div><dt>Target weight</dt><dd>{pct(name.target)}</dd></div>
        <div><dt>Annualized risk</dt><dd>{pct(row.risk)}</dd></div>
        <div><dt>Risk multiplier</dt><dd>{row.risk === null ? 'Unavailable' : row.scale.toFixed(4) + '×'}</dd></div>
        <div><dt>Cash target</dt><dd>{pct(row.target_cash)}</dd></div>
        <div><dt>Shares held</dt><dd>{name.units} · {name.locked} locked</dd></div>
      </dl>
      <p>Opening fill · {fill ? fill.side + ' ' + fill.units + ' at ' + money.format(fill.price) +
        ' · Fee ' + money.format(fill.fee) : 'None'}<br/>
        Next open · {order ? order.side + ' ' + order.quantity + ' requested' :
          step === 235 ? 'End of tape' : row.risk === null ? 'Waiting for history' : 'No order'}</p>
      <p>Account value {money.format(row.nav)} · Settled {money.format(row.settled)} ·
        Unsettled {money.format(row.unsettled)} · Receivable {money.format(row.receivables)}</p>
      <p>Independent checks covered {selected.proof.target_cells.toLocaleString('en-US')} weights
        and {selected.proof.fills} simulated fills over {selected.proof.sessions} sessions.</p>
    </div>
    <details className="space-y-2">
      <summary className="cursor-pointer">Rule and replay identifiers</summary>
      <p>At least four of six 21-session blocks must be positive, with a positive total.
        The latest 21 sessions are excluded from the signal. Inverse volatility uses 63 daily returns
        through the close. Each weight is capped at 20%. Prior portfolio risk can reduce exposure
        to target 10% annual volatility. Fills use at most 1% of prior volume and settled cash.</p>
      <p>The account uses whole shares at the next opening. The fractional close proxy is separate.
        Pending bonus shares remain locked. All dates and amounts are fictional.</p>
      {(['run_id', 'protocol', 'recording', 'engine'] as const).map(key =>
        <p key={key}>{key === 'run_id' ? 'Run' : key} · <code className="break-all text-xs">{report[key]}</code></p>)}
    </details>
    <button type="button" className="button secondary" onClick={download}>Download both excerpts</button>
  </div>;
}

export default function PersistenceEvidence() {
  const [artifact, setArtifact] = useState<{report: Report; bytes: ArrayBuffer} | null>(null);
  const [status, setStatus] = useState<'idle' | 'loading' | 'failed'>('idle');

  async function open() {
    setStatus('loading');
    try {
      const response = await fetch(asset, {cache: 'no-store', signal: AbortSignal.timeout(10000)});
      if (!response.ok) throw new Error();
      const bytes = await response.arrayBuffer();
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
      if (Array.from(hash, n => n.toString(16).padStart(2, '0')).join('') !== sha) throw new Error();
      const report: Report = JSON.parse(new TextDecoder().decode(bytes));
      if (report.classification !== 'synthetic-only' || report.execution !== 'disabled') throw new Error();
      setArtifact({report, bytes});
      setStatus('idle');
    } catch {
      setStatus('failed');
    }
  }

  return <section aria-labelledby="persistence-heading" className="flagship-panel min-w-0 space-y-3">
    <h2 id="persistence-heading">Momentum decision replay</h2>
    <p>Synthetic only · Execution disabled · No forward evidence</p>
    <p>Follow a ten-stock rule from the first signal through sizing, the next opening and settlement.
      Compare costs at the same twelve checkpoints.</p>
    {status === 'failed' && <p role="alert">Could not load and verify the synthetic evidence. Results withheld.</p>}
    {artifact ? <Inspect {...artifact}/> :
      <button type="button" className="button secondary" onClick={open} disabled={status === 'loading'}>
        {status === 'loading' ? 'Verifying…' : status === 'failed' ? 'Retry verification' : 'Inspect synthetic decisions'}
      </button>}
  </section>;
}
