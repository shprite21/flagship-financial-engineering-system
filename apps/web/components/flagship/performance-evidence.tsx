'use client';

import evidence from '../../../../research/performance/dashboard.json';
import { performanceTone } from '@/lib/performance-colors';

const percent=(x:number)=>(x*100).toFixed(2)+'%';
const fixed=(x:number)=>x.toFixed(2);

export default function PerformanceEvidence(){
  function download(){
    const url=URL.createObjectURL(new Blob([JSON.stringify(evidence,null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download='fes-performance-evidence.json';link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <section className="flagship-panel space-y-3" aria-labelledby="performance-evidence-heading">
    <h2 id="performance-evidence-heading">Research performance experiments</h2>
    <p>{evidence.status}. {evidence.notice}</p>
    <div className="overflow-x-auto"><table className="w-full text-left text-sm">
      <caption className="text-left">Matched comparisons; each row uses its own stated experiment.</caption>
      <thead><tr>{['Experiment','Control','Candidate','Interpretation'].map(x=><th scope="col" className="p-2" key={x}>{x}</th>)}</tr></thead>
      <tbody>
        <tr className="border-t"><th scope="row" className="p-2">HMM · 2021–2025 · 5 bp</th>
          <td className="p-2">Daily Sharpe {fixed(evidence.regime.baseline.sharpe)}; turnover {fixed(evidence.regime.baseline.annual_turnover)}×</td>
          <td className="p-2">21-session Sharpe {fixed(evidence.regime.monthly.sharpe)}, turnover {fixed(evidence.regime.monthly.annual_turnover)}×</td>
          <td className="p-2">{evidence.regime.classification}. Static Sharpe was {fixed(evidence.regime.monthly_static.sharpe)}. At a 5% volatility target, static led {fixed(evidence.regime.targeted_static)} to {fixed(evidence.regime.targeted_hmm)}.</td></tr>
        <tr className="border-t"><th scope="row" className="p-2">99% VaR · 1,508 matched dates</th>
          <td className="p-2">Gaussian breaches {percent(evidence.risk.baseline_rate)}</td>
          <td className="p-2">Filtered historical breaches {percent(evidence.risk.candidate_rate)}</td>
          <td className="p-2">{evidence.risk.classification}. Adjusted joint-score interval includes zero.</td></tr>
        <tr className="border-t"><th scope="row" className="p-2">Hedging · 256 paired GBM seeds</th>
          <td className="p-2">Fixed threshold cost ${fixed(evidence.hedge.baseline.hedge_cost)}; delta RMSE {fixed(evidence.hedge.baseline.delta_rmse)}</td>
          <td className="p-2">Risk objective cost ${fixed(evidence.hedge.candidate.hedge_cost)}; delta RMSE {fixed(evidence.hedge.candidate.delta_rmse)}</td>
          <td className="p-2">{evidence.hedge.classification}. Both mean marked P&amp;Ls remain negative.</td></tr>
        <tr className="border-t"><th scope="row" className="p-2">BTC · one-hour price forecast</th>
          <td className="p-2">Price-only MAE ${fixed(evidence.sentiment.price_only_mae)}</td>
          <td className="p-2">Extended sentiment MAE ${fixed(evidence.sentiment.extended_mae)}</td>
          <td className="p-2">{evidence.sentiment.classification}. {evidence.sentiment.limitation}</td></tr>
      </tbody>
    </table></div>
    <p>{evidence.spreads.note}</p>
    <details><summary>All ten portfolio controls · 252-session formation · 5 bp</summary>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th scope="col">Allocation</th><th scope="col">Sharpe</th><th scope="col">CAGR</th><th scope="col">Volatility</th></tr></thead>
        <tbody>{evidence.portfolio.map(row=><tr key={row.policy}><th scope="row">{row.policy.replaceAll('_',' ')}</th><td>{fixed(row.sharpe)}</td>
          <td className={performanceTone('return',row.annualized_return)}>{percent(row.annualized_return)}</td><td>{percent(row.realized_volatility)}</td></tr>)}</tbody></table></div>
      <p>Common surviving six-stock universe; historical results are exploratory. Mathematical complexity did not uniformly improve performance.</p>
    </details>
    <button className="button secondary" onClick={download}>Download experiment summary and hashes</button>
  </section>;
}
