'use client';

import { useState } from 'react';
import type { ReactNode } from 'react';
import { flagshipModules } from '@/lib/flagship/modules';
import { performanceTone } from '@/lib/performance-colors';
import strategies from '../../../../research/validation/results/summary.json';
import models from '../../../../research/execution/model-results.json';
import audit from '../../../../research/execution/paper-store-audit.json';
import nse from '../../../../research/validation/nse-paper-reference/result-2026-12-11.json';
import publisher from '../../../../research/validation/nse-paper-reference/publisher-warmup.json';
import warmup from '../../../../research/validation/nse-paper-reference/warmup-result.json';
import identities from '../../../../research/validation/nse-paper-reference/identity.json';
import identityViews from '../../../../research/validation/nse-paper-reference/identity-views.json';
import bonus from '../../../../research/validation/nse-paper-reference/bonus.json';
import admission from '../../../../research/validation/nse-paper-reference/bonus-admission-2025.json';
import views from '../../../../research/validation/nse-paper-reference/disclosure-views.json';
import PerformanceEvidence from './performance-evidence';
import PersistenceEvidence from './persistence-evidence';

function BonusAdmission(){
  const [index,setIndex]=useState(0);
  const view=admission.views[index];
  const labels={
    CML68455:'Admission notice', CML68469:'ISIN correction', CML68472:'ISIN change',
    allotment:'Allotment filing', '2025-06-17':'June 17 EQ report', '2025-06-18':'June 18 EQ report',
  };
  return <section aria-label="Bonus admission evidence" className="min-w-0 space-y-2 rounded border p-3">
    <h3>When were the bonus shares admitted to trading?</h3>
    <p className="text-sm">Separate exchange and issuer evidence. Date-only reconstruction uses the next
      Indian calendar day. Local evidence uses the actual archive receipts.</p>
    <label className="flex flex-wrap items-center gap-2">Admission cutoff
      <select className="min-w-0 max-w-full rounded border bg-background p-2" value={index}
        onChange={e=>setIndex(Number(e.target.value))}>
        {admission.views.map((row,i)=><option key={row.mode+row.cutoff} value={i}>
          {row.cutoff.slice(0,10)} · {row.mode==='local_receipt'?'Local receipts':'Reconstructed'}
        </option>)}
      </select>
    </label>
    <div aria-live="polite" className="space-y-1 text-sm">
      <p>Cutoff {view.cutoff}</p>
      {!view.visible.length&&<p>No matching evidence available at this cutoff.</p>}
      {view.announced_admission&&<p>Scheduled admission {view.announced_admission} · Record date {view.record_date}.</p>}
      {view.annexure_isin&&<p>Original annexure {view.annexure_isin}.
        {view.corrected_isin?' Corrected ISIN '+view.corrected_isin+'.':' No correction visible yet.'}</p>}
      {view.allotted_units!==null&&<p>Issuer allotment {view.allotment} · {view.allotted_units.toLocaleString('en-IN')} shares across the issue.</p>}
      {view.effective_admission&&<p>Exchange admission effective {view.effective_admission}.</p>}
      {Object.entries(view.cash_file_isins).map(([day,isin])=><p key={day}>EQ file {day} · {isin}</p>)}
      <p>Account credit and sale permission are unknown. Inventory stays locked.</p>
    </div>
    <div className="flex flex-wrap gap-3">{view.visible.map(name=>{
      const key=name as keyof typeof labels;
      return <a key={name} className="underline" href={admission.sources[key].url}>{labels[key]}</a>;
    })}</div>
  </section>;
}

function IdentityAudit(){
  const [index,setIndex]=useState(0);
  const [cutoff,setCutoff]=useState(0);
  const [basis,setBasis]=useState(2);
  const event=identities.events[index];
  const symbol=event.symbol as keyof typeof views;
  const snapshot=views[symbol][cutoff];
  const identity=identityViews[symbol][basis];
  const facts: {disclosure?:string; allotment?:string; issuance?:string; listing?:string|null}=snapshot.facts;
  const listing=identities.sources[event.listing as keyof typeof identities.sources];
  return <section aria-label="NSE identifier history" className="space-y-3 border-t pt-3">
    <h3>When did the identifier change?</h3>
    <label className="flex flex-wrap items-center gap-2">Security
      <select className="rounded border bg-background p-2" value={index} onChange={e=>{setIndex(Number(e.target.value));setCutoff(0);}}>
        {identities.events.map((r,i)=><option key={r.symbol} value={i}>{r.symbol}</option>)}
      </select>
    </label>
    <label className="flex flex-wrap items-center gap-2">Identifier evidence
      <select className="min-w-0 max-w-full rounded border bg-background p-2" value={basis} onChange={e=>setBasis(Number(e.target.value))}>
        {identityViews[symbol].map((v,i)=><option key={v.label} value={i}>{v.label}</option>)}
      </select>
    </label>
    <p className="text-sm">{basis===0?'At midnight in India, a prior notice is eligible. The session’s final cash file is withheld until the following day.':
      basis===1?'At midnight in India on each session date, the local archive had received neither source.':
      'Both sources were captured by '+identity.rows[0].cutoff.slice(0,10)+' UTC. These records are retrospective.'}</p>
    {basis===2&&<p>Trade ex-date {event.trade_ex_date} · {event.split_multiple} for 1 split · {event.bonus_per_post_split_share} bonus per post-split share.</p>}
    <div aria-live="polite" className="grid gap-2 md:grid-cols-3">{identity.rows.map(r=>
      <div key={r.session} className="min-w-0 rounded border p-2 text-sm">
        <strong>{r.session}</strong>
        <p>Trade ISIN <code>{r.trade_isin??'Unavailable'}</code></p>
        <p>File ISIN <code>{r.reported_isin??'Unavailable'}</code></p>
        {r.discrepancy&&<p className="text-amber-300">The cash file still used the previous ISIN.</p>}
      </div>)}</div>
    <h3>What could the later company report confirm?</h3>
    <label className="flex flex-wrap items-center gap-2">Disclosure cutoff
      <select className="rounded border bg-background p-2" value={cutoff} onChange={e=>setCutoff(Number(e.target.value))}>
        {views[symbol].map((v,i)=><option key={v.cutoff} value={i}>{v.cutoff}</option>)}
      </select>
    </label>
    <div aria-live="polite">
      {'disclosure' in facts ? <p>Report dated {facts.disclosure}. {'allotment' in facts ? 'Allotment '+facts.allotment : 'Issuance '+facts.issuance}.
        {' '}Listing {facts.listing??'unconfirmed in this report'}.</p>
        : <p>Report withheld. A date-only disclosure becomes eligible the following day.</p>}
      <p>Account credit and sale availability remain unverified.</p>
    </div>
    <div className="flex flex-wrap gap-3">{basis!==1&&<a className="underline" href={listing.url}>NSE listing notice</a>}
      {'disclosure' in facts&&<a className="underline" href={bonus.sources[symbol].url}>Company report</a>}</div>
    {symbol==='BAJFINANCE'&&basis===2&&<BonusAdmission/>}
  </section>;
}

const costs = [
  { label: '0 bp', result: 'zero_bps_reexecuted' },
  { label: '5 bp', result: 'net' },
  { label: '10 bp', result: 'ten_bps_reexecuted' },
] as const;
const percent = (value: number) => (100 * value).toFixed(2) + '%';
const dollars = (value: number) => value.toLocaleString('en-US', {
  style: 'currency', currency: 'USD', maximumFractionDigits: 0,
});
const project = 'https://github.com/shprite21/flagship-financial-engineering-system/blob/main/';

function ReturnValue({ value }: { value: number }) {
  return <span className={performanceTone('return', value)}>{percent(value)}</span>;
}

export default function ResearchEvidence({ navigate }: { navigate: (page: string) => void }) {
  const [cost, setCost] = useState<(typeof costs)[number]['result']>('net');
  const [nseDate, setNseDate] = useState(nse.last_session);
  const [extended, setExtended] = useState(true);
  const sessions = extended ? publisher.sessions : publisher.sessions.filter(row => row.date >= nse.first_session);
  const session = sessions.find(row => row.date === nseDate) ?? sessions[0];
  const hours = nse.sessions.find(row => row.date === session.date);
  const notices = [...warmup.earlier_notices, ...nse.corporate_actions.map(row=>({
    ...row, first_report:row.exchange_report_dates[0]
  }))].filter(row => row.ex_date === session.date);
  const receipt = (iso: string) => new Date(iso).toISOString().slice(0,19).replace('T',' ') + ' UTC';
  const hedge = models.derivatives.market_making;
  const paths = hedge.mean_across_paths;
  const risk = models.risk.holdout_one_session;
  const interval = strategies.regime.paired_inference.bonferroni_97_5_percent_interval;
  const paper = audit.terminal_v2['flagship/survival/registry.sqlite'];

  function section(index: number, children: ReactNode) {
    const workbench = flagshipModules[index];
    return <section className="flagship-panel space-y-3">
      <h2>{workbench.name}</h2>
      {children}
      <div className="flex flex-wrap items-center gap-4">
        <button className="button secondary" onClick={() => navigate(workbench.name)}>Open workbench</button>
        <a className="underline" href={project + 'docs/modules/' + workbench.document + '.md'}>Methods and source</a>
      </div>
    </section>;
  }

  return <div className="flagship-workspace">
    <h1>Research evidence</h1>
    <PerformanceEvidence/>
    {section(0, <>
      <p>Can a three-state HMM allocate between equity signals more effectively than equal strategy budgets?</p>
      <p>{strategies.input.oos_first} through {strategies.input.oos_last} · {strategies.sessions.toLocaleString('en-US')} historical sessions</p>
      <fieldset className="flex flex-wrap items-center gap-2">
        <legend>Execution cost per dollar traded</legend>
        {costs.map(option => <button key={option.result} type="button" aria-pressed={cost === option.result}
          className={cost === option.result ? 'button primary' : 'button secondary'} onClick={() => setCost(option.result)}>{option.label}</button>)}
      </fieldset>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{['Allocation', 'Sharpe', 'CAGR', 'Max drawdown'].map(title => <th scope="col" className="p-2" key={title}>{title}</th>)}</tr></thead>
        <tbody>{(['baseline', 'candidate'] as const).map(policy => {
          const row = strategies.regime[policy][cost];
          return <tr key={policy} className="border-t"><th scope="row" className="p-2">{policy === 'baseline' ? 'Static budgets' : 'HMM budgets'}</th>
            <td className="p-2">{row.sharpe.toFixed(2)}</td><td className="p-2"><ReturnValue value={row.cagr}/></td>
            <td className="p-2"><ReturnValue value={row.max_drawdown}/></td></tr>;
        })}</tbody></table></div>
      <p>At 5 bp, HMM annual traded notional was {strategies.regime.candidate.annual_traded_notional_over_equity.toFixed(2)}× equity.
        The paired 97.5% block-bootstrap interval for the Sharpe difference was [{interval.map(v => v.toFixed(2)).join(', ')}].</p>
    </>)}
    {section(1, <p>KO and PEP failed the formation-period cointegration screen in all ten folds. Both accounts stayed in cash throughout the same {strategies.sessions.toLocaleString('en-US')} sessions. Turnover and return were zero. Sharpe is undefined.</p>)}
    {section(2, <p>Across {hedge.seed_pairs} pairs of synthetic paths, delta hedging reduced mean residual delta RMSE from {paths.unhedged.delta_rmse_shares.toFixed(1)} to {paths.delta_hedged.delta_rmse_shares.toFixed(1)} shares.
      Mean marked net P&amp;L moved from <span className={performanceTone('pnl', paths.unhedged.net_pnl)}>{dollars(paths.unhedged.net_pnl)}</span> to <span className={performanceTone('pnl', paths.delta_hedged.net_pnl)}>{dollars(paths.delta_hedged.net_pnl)}</span>.</p>)}
    {section(3, <p>From {risk.first} to {risk.last}, realized one-day losses exceeded 95% VaR on {risk.var_exceedances} of {risk.observations.toLocaleString('en-US')} sessions ({percent(risk.exceedance_rate)}).
      On breach days, losses averaged {dollars(risk.mean_loss_on_var_breaches_usd)} against forecast ES of {dollars(risk.mean_forecast_es_on_var_breaches_usd)} per $100,000.</p>)}
    <PersistenceEvidence/>
    <section aria-labelledby="nse-reference-heading" className="flagship-panel space-y-3">
      <h2 id="nse-reference-heading">NSE session and price audit</h2>
      <label className="flex flex-wrap items-center gap-2">Audit window
        <select className="max-w-full rounded border bg-background p-2" value={extended?'full':'recent'}
          onChange={e => {setExtended(e.target.value==='full'); setNseDate(nse.last_session);}}>
          <option value="full">June–December · {warmup.sessions} sessions</option>
          <option value="recent">September–December · {nse.observed_sessions} sessions</option>
        </select>
      </label>
      {extended ? <>
        <p>From {sessions[sessions.length-1].date} through {sessions[0].date}, the NSE cash and press reports agreed on
          {' '}{warmup.matched_fields.toLocaleString('en-US')} price and volume fields. Authenticated FYERS observations remain at {publisher.authenticated_fyers_observations}.</p>
        <dl className="grid gap-2 sm:grid-cols-2">
          {([['Ten stocks',publisher.scopes.stocks],['Nifty BeES',publisher.scopes.etf]] as const).map(([label,scope])=>
            <div className="min-w-0 rounded border p-3" key={label}>
              <dt>{label}</dt><dd className="font-mono">{scope.matched_fields.toLocaleString('en-US')} matched fields</dd>
              <dd><details><summary className="cursor-pointer">Baseline SHA-256</summary>
                <code className="break-all text-xs">{scope.baseline_sha256}</code></details></dd>
            </div>)}
        </dl>
        <p>Both checks rejected a missing session, absent cash report, changed ISIN, late receipt and one-paise revision.</p>
      </> : <p>Across {nse.observed_sessions} sessions from {nse.first_session} through {nse.last_session}, two exchange reports agreed on the open, high, low, close and volume
        for {nse.exchange_bars} daily bars across ten stocks and their ETF benchmark. The official close differed from the last trade
        on {nse.official_close_different_from_last} bars. FYERS candle reconciliation is pending.</p>}
      <label className="flex flex-wrap items-center gap-2">Audited session
        <select className="rounded border bg-background p-2" value={session.date} onChange={e => setNseDate(e.target.value)}>
          {sessions.map(row => <option key={row.date}>{row.date}</option>)}
        </select>
      </label>
      <div aria-live="polite" className="space-y-2">
      <p>Cash report acquired {receipt(session.cash_received)}<br/>Press report acquired {receipt(session.press_received)}</p>
      <p>Scheduled open {session.open_ist} IST. {session.stock_close_ist === session.etf_close_ist ?
        'Stock continuous close' : 'Stock auction close'} {session.stock_close_ist} IST.
        ETF continuous close {session.etf_close_ist} IST.</p>
      {session.stock_close_ist === session.etf_close_ist ?
        <p>Before the August 3 auction rollout, the replay uses normal market hours. Intraday exceptions remain unverified.</p> :
        <p>Stock eligibility is inferred from daily futures records. Individual auction outcomes remain unverified.</p>}
      <p>Clearing settlement {session.number} was scheduled for {session.settlement}
        {hours?.scheduled_payout_ist ? `, with a clearing payout at ${hours.scheduled_payout_ist} IST.` : '.'}</p>
      {notices.map(row=><p key={row.symbol}>{row.symbol} · {row.purpose} · First report in this window {row.first_report}. Account credit unverified.</p>)}
      </div>
      <div className="flex flex-wrap gap-3">
        {session.date !== nse.last_session && <button type="button" className="underline" onClick={()=>setNseDate(nse.last_session)}>Latest session</button>}
        <a className="underline" href={session.schedule_url}>NSE Clearing schedule</a>
        <a className="underline" href={publisher.auction_rule}>Auction rollout notice (ZIP)</a>
        {hours?.scheduled_payout_ist&&<a className="underline" href={nse.sources.CMPT77037}>Special payout notice</a>}
      </div>
      {extended && <section aria-label="Historical paper replay" className="space-y-2 border-t pt-3">
        <h3>Historical paper replay</h3>
        <p>The adapter required {warmup.replay.accepted_sessions} sessions. Its first modeled decision was on {warmup.replay.first_decision},
          with the first simulated fill on {warmup.replay.first_fill}.</p>
        <p>{warmup.replay.decisions} historical decisions · {warmup.replay.simulated_fills} simulated fills · {warmup.replay.forward_observations} forward observations</p>
        <p>Receipt and settlement times in the simulation were hypothetical. This replay provides no broker confirmation.</p>
      </section>}
      <IdentityAudit/>
    </section>
    <section className="flagship-panel space-y-3"><h2>Forward execution evidence</h2>
      <p>The {audit.inspected_utc.slice(0, 10)} audit found {paper.demo_registrations} demo registrations, {paper.manual_signals} forward signals and {paper.manual_observations} recorded observations. A verified strategy fill history is still pending.</p>
      <div className="flex flex-wrap items-center gap-4"><button className="button secondary" onClick={() => navigate('Deployments')}>Paper deployments</button>
        <a className="underline" href={project + 'research/execution/README.md'}>Execution evidence and replay</a></div>
    </section>
  </div>;
}
