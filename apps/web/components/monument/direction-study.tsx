"use client";

import {useEffect,useRef,useState} from "react";
import {Download,X} from "lucide-react";
import {directionExport,directionStudy,initial,type Direction,type DirectionRow,type Selection} from "@/lib/monument-direction";

const names=["Zero return","Training frequency","Historical mean","Momentum","Historical volatility","EWMA","Index IV",
  "M0 · Spot","M1 · + futures","M2 · + options","M3 · + stocks","M4 · + stock futures","M5 · + stock options",
  "M6 · + regime","Spot + options","Omit index futures","Omit index options","Omit stock activity","Omit stock futures"];
const groups=[
  {name:"Nested models",indices:[7,8,9,10,11,12,13,14]},
  {name:"Benchmarks",indices:[0,1,2,3,4,5,6]},
  {name:"Omissions",indices:[12,15,16,17,18,11]},
];
const states=["Down","Flat","Up"],colors=["var(--pe)","var(--text)","var(--ce)"];
const format=(v:number|null,d=4)=>v===null?"—":v.toFixed(d);
const pct=(x:number|null|undefined)=>x==null?"—":(x*100).toFixed(1)+"%";
const interval=(x:number[]|null)=>x?x.map(v=>format(v)).join(" to "):"—";
const reasons:Record<string,string>={
  missing_feature:"Missing member data",constant_feature:"Constant feature",insufficient_training:"Insufficient history",
  solver_failed:"Fit failed",zero_variance:"No variation",nonconsecutive:"Gaps in paired dates",short_sample:"Fewer than 60 pairs",
  benchmark:"Reference model",no_variation:"No usable loss variation",depth:"Insufficient depth",budget:"Insufficient capital",
};
function cash(x:number|null){
  return <span style={{color:x==null||!x?"var(--text)":x>0?"var(--ok)":"var(--down)"}}>
    {x==null?"—":(x/100).toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2})}
  </span>;
}

function History({rows,model,at,choose}:{rows:DirectionRow[];model:number;at:number;choose:(i:number)=>void}){
  const x=(i:number)=>40+i*535/79,y=(p:number)=>141-127*p;
  const points=rows.map(r=>r.issue.estimates[model].probabilities);
  return <>
    <div className="mn-v-legend">{states.map((name,j)=><span key={name} style={{color:colors[j]}}>● {name}</span>)}</div>
    <svg viewBox="0 0 600 170" role="img" aria-label="Class probability history">
      {[0,.5,1].map(p=><g key={p}><path d={"M40 "+y(p)+"H575"} stroke="var(--line)"/>
        <text x="32" y={y(p)+4} textAnchor="end">{p*100}%</text></g>)}
      <path d={"M"+x(at)+" 8V146"} stroke="var(--gold)" strokeDasharray="3 3"/>
      {colors.map((color,j)=><g key={color} stroke={color} fill={color}>
        {points.map((p,i)=>{
          if(!p)return null;
          const previous=points[i-1];
          return <g key={i}>
            {previous&&<line x1={x(i-1)} x2={x(i)} y1={y(previous[j])} y2={y(p[j])} strokeWidth="1.5"/>}
            <circle cx={x(i)} cy={y(p[j])} r={i===at?3:.7}/>
          </g>;
        })}
      </g>)}
      {[0,20,40,60,79].map(i=><text key={i} x={x(i)} y={165} textAnchor="middle">{rows[i].issue.due.slice(5,10)}</text>)}
      {rows.map((m,i)=><rect key={m.id} x={x(i)-3.4} y={0} width="6.8" height="146" fill="transparent"
        style={{cursor:"crosshair"}} onClick={()=>choose(i)}>
        <title>{m.issue.due.slice(0,10)+" · "+states.map((s,j)=>s+" "+pct(points[i]?.[j])).join(" · ")}</title>
      </rect>)}
    </svg>
  </>;
}

function Results({saved,load}:{saved:Direction;load:(s:Selection)=>void}){
  const [fold,setFold]=useState(1),[group,setGroup]=useState(0),[model,select]=useState(13),[at,choose]=useState(79);
  const {request,summary,matches,training}=saved.body;
  const rows=matches.slice(fold*80,fold*80+80),s=summary[fold],score=s.scores[model],pair=score.paired;
  const row=rows[at],issue=row.issue,o=issue.origin,e=issue.estimates[model],loss=row.losses[model];
  const window=training[fold*4+Math.floor(at/20)],fit=window.fits.find(f=>f.model===e.model);
  const gap=rows.findIndex(m=>m.issue.estimates[model].reason);
  const price=row.options.find(p=>p.side===loss.side);
  const first=rows.findIndex(m=>m.common&&m.options.some(p=>p.side===m.losses[model].side&&!p.reason));
  return <>
    <div className="mn-c-tools">
      <div className="mn-tabs">{["Validation","Reserved test"].map((label,i)=><button key={label}
        aria-pressed={i===fold} onClick={()=>{setFold(i);choose(79);}}>{label}</button>)}</div>
      <label>Training<select aria-label="Direction training" value={request.window}
        onChange={e=>load({...request,window:e.target.value as Selection["window"]})}>
        <option value="rolling">Rolling · 160 sessions</option><option value="expanding">Expanding</option>
      </select></label>
      <label>Stock derivatives<select aria-label="Direction coverage" value={request.scenario}
        onChange={e=>load({...request,scenario:e.target.value as Selection["scenario"]})}>
        <option value="complete">Complete</option><option value="late">Delay SIM-01</option>
      </select></label>
    </div>
    <div className="mn-b-metrics mn-b-check" aria-label="Direction sample">
      <span>Target window · UTC<b>{rows[0].issue.due.slice(0,10)} – {rows[79].issue.due.slice(0,10)}</b></span>
      <span>Common dates<b>{s.common} / 80</b></span>
      <span>Wide / narrow range<b>{s.wide} / {s.common-s.wide}</b></span>
      <span>Paired Δ vs M0<b>{model===7?"Reference":format(pair.delta)}</b></span>
      <span>95% HAC interval<b>{interval(pair.hac)}</b></span>
    </div>
    <div className="mn-c-columns mn-v-panel">
      <section>
        <div className="mn-b-name"><div className="mn-tabs">{groups.map((g,i)=><button key={g.name}
          aria-pressed={i===group} onClick={()=>{setGroup(i);select(i===0?13:g.indices[0]);}}>{g.name}</button>)}</div>
          <em>Lower Brier is better</em></div>
        <table aria-label="Direction models">
          <thead><tr><th>Model</th><th>Dates</th><th>Eligible</th><th>Common</th><th>Δ vs M0</th><th>Net ₹</th></tr></thead>
          <tbody>{groups[group].indices.map(j=>{
            const a=s.scores[j];
            return <tr key={a.model} data-active={j===model}>
              <td><button aria-pressed={j===model} onClick={()=>select(j)}>{group===2&&j===11?"Omit stock options":names[j]}</button></td>
              <td>{a.eligible}</td><td>{format(a.available)}</td><td>{format(a.brier)}</td>
              <td>{j===7?"Ref":format(a.paired.delta)}</td><td>{cash(a.net_paise?.[0]??null)}</td>
            </tr>;
          })}</tbody>
        </table>
        <p>Eligible uses each model’s dates. Common uses the {s.common} dates with all 19 forecasts. Δ uses matched pairs.
          Net compares independent one-lot options on common dates.</p>
        <div className="mn-b-name"><strong>Class balance</strong><em>Flat within ±20 bp</em></div>
        <table aria-label="Class balance">
          <thead><tr><th>Common sample</th>{states.map(n=><th key={n}>{n}</th>)}</tr></thead>
          <tbody>{[score.forecast,s.observed].map((p,i)=><tr key={i}><td>{i?"Observed":"Mean forecast"}</td>
            {states.map((n,k)=><td key={n}>{pct(p?.[k])}</td>)}</tr>)}</tbody>
        </table>
        <p>Wide / narrow Brier {format(score.wide)} / {format(score.narrow)} · First / last 40 targets {format(score.first)} / {format(score.second)}</p>
      </section>
      <section>
        <div className="mn-b-name"><strong>{names[model]}</strong><em>Next close · Class probabilities</em></div>
        <History rows={rows} model={model} at={at} choose={choose}/>
        <div className="mn-v-scrub">
          <label htmlFor="mn-direction-target">Target {issue.due.slice(0,10)}</label>
          <input type="range" min={1} max={80} value={at+1} id="mn-direction-target" aria-label="Direction target" onChange={e=>choose(+e.target.value-1)}/>
          {gap!==-1&&<button onClick={()=>choose(gap)}>First gap</button>}
          {first!==-1&&<button onClick={()=>choose(first)}>First option</button>}
        </div>
        <div className="mn-b-metrics mn-b-check" aria-live="polite">
          {states.map((n,j)=><span key={n}>{n}<b>{pct(e.probabilities?.[j])}</b></span>)}
          <span>Observed<b>{states[row.actual]}</b></span><span>Brier<b>{format(loss.brier)}</b></span>
        </div>
        <p>Issued {o.end.slice(0,10)} 10:00 UTC · {o.wide?"Wide":"Narrow"} range · {row.common?"Common date":"Outside common sample"}</p>
        {e.reason?<p role="status">{reasons[e.reason]}. Forecast withheld.
          {o.fields.stock_basis===null&&" SIM-01 future unavailable."}{o.fields.stock_iv===null&&" SIM-01 option unavailable."}</p>:
          <p>{price?<>Hypothetical {loss.side} · {price.reason?reasons[price.reason]:<>Net ₹ {cash(price.net_paise[0])}</>}</>:
            "Abstain · Direction or probability margin below threshold."}</p>}
        <div className="mn-v-pairs"><b>{pair.count} pairs · Spot-only reference</b>
          {pair.reason?<p>{reasons[pair.reason]}. No interval reported.</p>:<>
            <p>95% block intervals · 5 days {interval(pair.block5)} · 10 days {interval(pair.block10)}</p>
            <p>HAC p {format(pair.p_value)} · BY upper bound {format(pair.adjusted)} · Exploratory</p></>}
        </div>
      </section>
    </div>
    <details>
      <summary>Inputs and contributions to up versus down log odds</summary>
      <p>Sessions {window.first}–{window.last} · Through {window.through.slice(0,10)} 10:00 UTC · Forecast {row.id}</p>
      {fit?<><p>{fit.samples} eligible training labels · Strongest correlation {fit.strongest_pair?.join(" / ")} {format(fit.correlation)}</p>
        {fit.reason?<p>{reasons[fit.reason]}</p>:<table aria-label="Log odds contributions">
          <thead><tr><th>Term</th><th>Input</th><th>Mean</th><th>Scale</th><th>Down β</th><th>Flat β</th><th>Up β</th><th>Contribution</th></tr></thead>
          <tbody>{["Intercept",...fit.columns].map((k,i)=><tr key={k}><td>{k}</td>
            <td>{i?format(o.fields[k as keyof typeof o.fields],6):1}</td><td>{i?format(fit.means[i-1],6):"—"}</td>
            <td>{i?format(fit.scales[i-1],6):"—"}</td>{fit.coefficients[i].map((v,j)=><td key={j}>{format(v,6)}</td>)}
            <td>{format(e.terms[i]??null,6)}</td></tr>)}</tbody>
        </table>}</>:<p>Benchmark without fitted slopes. The forecast uses only the recorded input window.</p>}
    </details>
    <details>
      <summary>Calibration, hypothetical options and cost stress</summary>
      <div className="mn-c-columns"><section>
        <table aria-label="Up calibration"><thead><tr><th>Up probability</th><th>Dates</th><th>Mean</th><th>Observed</th></tr></thead>
          <tbody>{score.calibration.map((b,i)=><tr key={i}><td>{["Below ⅓","⅓ to below ⅔","⅔ and above"][i]}</td>
            <td>{b.count}</td><td>{pct(b.predicted)}</td><td>{pct(b.observed)}</td></tr>)}</tbody></table>
        <p>Common dates · {score.cases} option cases · {score.abstained} abstentions · {score.excluded} depth or budget exclusions</p>
        <p>Gross ₹ {cash(score.gross_paise)} · Net {score.net_paise?.map((v,j)=><span key={j}> {j+1}× ₹ {cash(v)} </span>)??"—"}</p>
      </section><section>
        <p>Strike {format(o.close,2)} · Open {format(row.opening,2)} at 03:45 UTC · Depth {row.depth} · Close {format(row.close,2)}</p>
        <table aria-label="Hypothetical option prices"><thead><tr><th>Side</th><th>Fair</th><th>Ask</th><th>Payoff ₹</th><th>Net ₹</th></tr></thead>
          <tbody>{row.options.map(p=><tr key={p.side}><td>{p.side}</td><td>{format(p.fair,2)}</td>
            <td>{format(p.ask_paise[0]/100,2)}</td><td>{format(p.intrinsic_paise/100,2)}</td>
            <td>{p.reason?reasons[p.reason]:cash(p.net_paise[0])}</td></tr>)}</tbody></table>
      </section></div>
      <p>Independent ₹100,000 examples. Up or down probability ≥50% with ≥10 percentage points over the opposite direction.
        Buy 50 units at the modeled next open, settle at intrinsic value. Stress multiplies the 1% half spread and ₹20 fee.
        No orders or account returns.</p>
    </details>
    <details><summary>Protocol and evidence</summary>
      <p>320 fictional weekdays · Seed 73483 · 50 members · Daily weight resets · 160 initial sessions then 80 validation and 80 reserved outcomes.
        Refit every 20 closes. Wide means the current log high/low range exceeds its prior 20-session median.</p>
      <p>Stock delays withhold the first member’s future every 13th session and option every eighth. No imputation.
        Uncertainty needs 60 consecutive pairs with variation. Five HAC lags and 1,000 circular resamples per block length.
        Adjusted bounds cover 144 contrasts. No evidence of market performance.</p>
      <p>Protocol {saved.body.protocol} · Source {saved.body.source}</p>
    </details>
  </>;
}

export function DirectionStudy({restore,close}:{restore?:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [task,setTask]=useState<{target:Selection|string}>({target:restore??initial});
  const [{saved,error},update]=useState<{saved?:Direction;error?:string}>({});
  const load=(target:Selection|string)=>{update({});setTask({target});};
  useEffect(()=>{
    const modal=dialog.current!;
    modal.showModal();
    return ()=>modal.close();
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),45000);
    let active=true;
    const frame=requestAnimationFrame(()=>{
      directionStudy(task.target,controller.signal).then(result=>{
        if(!active)return;
        const url=new URL(window.location.href);
        url.searchParams.set("direction",result.id);
        window.history.replaceState(window.history.state,"",url);
        update({saved:result});
      }).catch(e=>{
        if(active)update({error:e instanceof Error&&e.name==="Error"?e.message:"Unavailable or inconsistent direction study."});
      }).finally(()=>clearTimeout(timer));
    });
    return ()=>{active=false;cancelAnimationFrame(frame);controller.abort();clearTimeout(timer);};
  },[task]);
  return <dialog ref={dialog} className="mn-log mn-breadth mn-c mn-v mn-direction" aria-labelledby="mn-direction-title"
    onCancel={e=>{e.preventDefault();close();}}>
    <div className="mn-log-title">
      <h2 id="mn-direction-title">Direction study</h2>
      <span>Synthetic walk-forward · Independent of chain · No signal · Execution disabled</span>
      {saved&&<a href={directionExport(saved.id)} download><Download size={14}/> Export direction</a>}
      <button aria-label="Close direction study" onClick={close}><X size={16}/></button>
    </div>
    {error?<p role="alert">{error} <button onClick={()=>load(task.target)}>Retry direction study</button>
      <button onClick={()=>load(initial)}>Run default study</button></p>:
      saved?<Results saved={saved} load={load}/>:<p role="status">Checking 160 targets across 19 models…</p>}
  </dialog>;
}
