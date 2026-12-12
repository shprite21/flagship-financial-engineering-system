'use client';

import {useMemo, useState} from 'react';
import {NativeSelect, NativeSelectOption} from '@/components/ui/native-select';

type Observation = {
  decision_at:string; instrument_id:string; symbol?:string; state:string; eligible:boolean;
  available_at?:string; effective_at?:string; source?:string; exit_proceeds_per_share?:number|null;
};
type Formation = {formation:string; eligible:number; unknown:number; unvalued_exits:number};

function displayTime(value:string) {
  return value.replace('T',' ').replace(/(?:Z|\+00:00)$/, ' UTC');
}

export function MembershipInspector({observations, formations}:{observations:Observation[]; formations:Formation[]}) {
  const [instant, setInstant] = useState(formations[0]?.formation);
  const [security, setSecurity] = useState('');
  const rows = useMemo(()=>observations.filter(row=>row.decision_at===instant),[observations,instant]);
  const selected = rows.find(row=>row.instrument_id===security) || rows[0];
  const coverage = formations.find(row=>row.formation===instant);
  if (!selected || !coverage) return null;
  return <section aria-label="Historical membership inspector" className="flagship-panel min-w-0">
    <h3>Historical membership</h3>
    <div className="flagship-fields">
      <label>Formation time<NativeSelect value={instant} onChange={event=>setInstant(event.target.value)}>
        {formations.map(row=><NativeSelectOption key={row.formation} value={row.formation}>{displayTime(row.formation)}</NativeSelectOption>)}
      </NativeSelect></label>
      <label>Security at formation<NativeSelect value={selected.instrument_id} onChange={event=>setSecurity(event.target.value)}>
        {rows.map(row=><NativeSelectOption key={row.instrument_id} value={row.instrument_id}>
          {row.symbol ? row.symbol+' · '+row.instrument_id : row.instrument_id}
        </NativeSelectOption>)}
      </NativeSelect></label>
    </div>
    <p>{coverage.eligible} eligible · {coverage.unknown} unknown · {coverage.unvalued_exits} unvalued exits</p>
    <dl className="my-3 grid gap-2 sm:grid-cols-3">
      <div><dt>Membership state</dt><dd>{selected.state}</dd></div>
      <div><dt>Effective at</dt><dd>{selected.effective_at ? displayTime(selected.effective_at) : 'Unknown'}</dd></div>
      <div><dt>Available at</dt><dd>{selected.available_at ? displayTime(selected.available_at) : 'Unknown'}</dd></div>
      {selected.state==='delisted'&&<div><dt>Exit proceeds per share</dt><dd>{selected.exit_proceeds_per_share ?? 'Unvalued'}</dd></div>}
    </dl>
    {selected.source&&<details><summary>Source for this state</summary><p className="break-all">{selected.source}</p></details>}
  </section>;
}
