const presentation = {
  green: {label: 'Green', tone: 'border-emerald-400/50 text-emerald-300'},
  yellow: {label: 'Yellow', tone: 'border-yellow-400/50 text-yellow-300'},
  red: {label: 'Red', tone: 'border-red-400/50 text-red-300'},
  warming: {label: 'Warming', tone: 'border-neutral-500 text-neutral-300'},
  unavailable: {label: 'Unavailable', tone: 'border-neutral-500 text-neutral-300'},
} as const;
const eligibilityLabel: Record<string, string> = {
  other_research_checks_required: 'May continue to other research checks',
  defer_for_review: 'Hold for review',
  ineligible: 'Ineligible',
  unavailable: 'No eligibility assessment',
};
const showNumber = (x: unknown) => typeof x === 'number' && Number.isFinite(x) ? x.toFixed(3) : '—';

export function EntropyStoplightResult({rows}: {rows: unknown[]}) {
  const last = rows.at(-1);
  if (!last || typeof last !== 'object') return null;
  const row = last as Record<string, unknown>;
  const status = (Object.keys(presentation) as Array<keyof typeof presentation>)
    .find(key => key === row.status) ?? 'unavailable';
  const state = presentation[status];
  return <section className="flagship-panel space-y-2" aria-label="Synthetic entropy stoplight">
    <div className="flagship-toolbar">
      <h3>Latest stoplight</h3>
      <strong className={'rounded border px-2 py-1 ' + state.tone}>{state.label}</strong>
      <span>{typeof row.date === 'string' ? row.date : '—'}</span>
    </div>
    <p>{eligibilityLabel[String(row.eligibility)] ?? eligibilityLabel.unavailable}. Synthetic diagnostic only; no direction or execution.</p>
    <p className="muted">Smoothed entropy {showNumber(row.smoothed_entropy)} · Green entry below {showNumber(row.green_enter)}
      {' · Red entry above '}{showNumber(row.red_enter)}</p>
    {typeof row.proposed === 'string' && row.proposed !== row.status &&
      <p>Pending {row.proposed} confirmation{typeof row.confirmations === 'number' ? ' (' + row.confirmations + ')' : ''}.</p>}
  </section>;
}
