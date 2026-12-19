"use client";

import {useEffect,useRef,useState} from "react";
import {Download,X} from "lucide-react";
import {defaults,fetchVariance,models,varianceExport,type FitWindow,type Match,type Model,
  type Settings,type Summary,type Variance} from "@/lib/monument-variance";

const labels:Record<Model,string>={
  last:"Last session",historical:"22-day mean",ewma:"EWMA",garch:"GARCH (1,1)",har:"HAR-RV",
  iv:"Index IV",har_iv:"HAR + index IV",regime:"Regime + dispersion",correlation:"Implied correlation",
  spread:"Correlation spread",divergence:"IV divergence",joint:"Joint model",bracket:"Interpolated joint",
};
const explanation:Record<Model,string>={
  last:"Last observed session variance.",
  historical:"Mean of the last 22 observed session variances.",
  ewma:"Squared close returns with 0.94 decay and a five-return starting mean.",
  garch:"Variance-targeted GARCH with squared daily log returns. Parameters refit every 20 sessions.",
  har:"Linear model of one-, five- and 22-session realized variance.",
  iv:"Total variance from a forward-ATM index call expiring at the next close.",
  har_iv:"HAR-RV with next-close index implied variance.",
  regime:"HAR + index IV, member return dispersion and a high-variance indicator.",
  correlation:"HAR + index IV with implied pair correlation across all 50 members.",
  spread:"HAR + index IV with implied less trailing 20-session correlation on the same exposures.",
  divergence:"HAR + index IV with the weighted stock volatility less index volatility at the target horizon.",
  joint:"HAR + index IV with implied correlation, correlation spread and IV divergence.",
  bracket:"Joint model using total variance interpolated between half and 1.5 times the target maturity.",
};
const num=(v:number|null,d=4)=>v===null?"—":v.toFixed(d);
const units=(v:number|null,d=3)=>v===null?"—":num(v*10000,d);
const date=(s:string)=>s.slice(0,10);
const range=(v:[number,number]|null)=>v?num(v[0])+" to "+num(v[1]):"—";
const reasons:Record<string,string>={
  benchmark:"Reference model",nonconsecutive:"Gaps between eligible dates",short_sample:"Fewer than 60 pairs",
  no_variation:"No usable loss variation",outside_variance_domain:"Variance outside model range",
  missing_feature:"Missing member IV",constant_feature:"Constant training feature",
  insufficient_history:"Insufficient history",singular_design:"Singular regression",solver_failure:"Solver failed",
  garch_fit_failed:"GARCH fit failed",
};
const palette=["#e19b54","#66c5bf","var(--pe)","#ff9fba","#72cd90","#dea4fa","#fed26a","var(--ce)",
  "#89a5ff","#5cc7d6","#d7b7a3","#8acee5","#b7ce69"];

function Path({rows,selected,reference,at,choose}:{rows:Match[];selected:number;reference:number;at:number;choose:(i:number)=>void}){
  const lines=[{name:"Realized",color:"var(--text)",series:rows.map(m=>m.realized as number|null)},
    ...Array.from(new Set([selected,reference])).map(j=>({name:labels[models[j]],color:palette[j],
      series:rows.map(m=>m.issue.estimates[j].variance)}))];
  const peak=Math.max(...lines.flatMap(l=>l.series.map(v=>v??0)));
  const x=(i:number)=>48+i*535/79, y=(v:number)=>154-136*v/peak;
  return <>
    <div className="mn-v-legend">{lines.map(l=><span key={l.name} style={{color:l.color}}>● {l.name}</span>)}</div>
    <svg viewBox="0 0 610 183" role="img" aria-label="One-session variance by target date">
      {[0,.5,1].map(f=><g key={f}>
        <path d={"M48 "+y(peak*f)+"H583"} stroke="var(--line)"/>
        <text x="38" y={y(peak*f)+4} textAnchor="end">{units(peak*f,2)}</text></g>)}
      <path d={"M"+x(at)+" 12V160"} stroke="var(--gold)" strokeDasharray="3 3"/>
      {lines.map(l=><g key={l.name} stroke={l.color} fill={l.color}>
        {l.series.map((v,i)=>{
          if(v===null)return null;
          const before=l.series[i-1];
          return <g key={i}>
            {before!=null&&<line x1={x(i-1)} y1={y(before)} x2={x(i)} y2={y(v)} strokeWidth="1.5"/>}
            <circle cx={x(i)} cy={y(v)} r={i===at?3:.7}/>
          </g>;
        })}
      </g>)}
      {[0,20,40,60,79].map(i=><text key={i} x={x(i)} y="178" textAnchor="middle">{date(rows[i].issue.due).slice(5)}</text>)}
      {rows.map((r,i)=><rect key={r.id} x={x(i)-3.4} y={0} width="6.8" height="161"
        fill="transparent" style={{cursor:"crosshair"}} onClick={()=>choose(i)}>
        <title>{date(r.issue.due)+" UTC · "+lines.map(l=>l.name+" "+units(l.series[i],5)).join(" · ")}</title>
      </rect>)}
    </svg>
  </>;
}

function Leaderboard({summary,selected,select}:{summary:Summary;selected:number;select:(i:number)=>void}){
  return <section>
    <div className="mn-b-name"><strong>Forecast comparison</strong><em>Lower QLIKE is better</em></div>
    <table aria-label="Forecast comparison">
      <thead><tr><th>Model</th><th>Eligible</th><th>All dates¹</th><th>Common²</th><th>MAE²</th><th>Paired Δ</th></tr></thead>
      <tbody>{summary.scores.map((s,j)=><tr key={s.model} data-active={j===selected}>
        <td><button aria-pressed={selected===j} onClick={()=>select(j)}>{labels[s.model]}</button></td>
        <td>{s.eligible} / {summary.matched}</td><td>{num(s.available_qlike,3)}</td>
        <td>{num(s.qlike,3)}</td><td>{units(s.mae,3)}</td>
        <td title={"Against "+labels[s.reference]+" on "+s.paired.count+" pairs"}>
          {s.model===s.reference?"Ref":num(s.paired.delta,3)}</td>
      </tr>)}</tbody>
    </table>
    <p>¹ QLIKE on each model’s eligible dates. ² QLIKE and mean absolute error on the {summary.common} dates shared by all 13 models.</p>
    <p>Paired Δ subtracts the reference loss on shared pairs. The last five rows compare against HAR + index IV. Other rows compare against EWMA.</p>
  </section>;
}

function RecordDetails({row,fit,selected}:{row:Match;fit:FitWindow;selected:number}){
  const p=row.issue,o=p.observation,m=models[selected],g=fit.garch;
  const regression=fit.fits.find(f=>f.model===m);
  return <details>
    <summary>Training window, inputs and calculation record</summary>
    <div className="mn-c-columns">
      <div>
        <p>Training sessions {fit.first}–{fit.last} · Through {date(fit.through)} 10:00 UTC · Refit after 20 sessions</p>
        <p>{explanation[m]}</p>
        {regression&&<>
          <p>{regression.samples} eligible training pairs · Condition {num(regression.condition,2)} · Residual RMSE {units(regression.residual_rmse)}</p>
          {regression.reason?<p role="status">{reasons[regression.reason]}</p>:
          <table aria-label="Training coefficients"><thead><tr><th>Term</th><th>Mean</th><th>Scale</th><th>Coefficient</th></tr></thead>
            <tbody><tr><td>Intercept</td><td>—</td><td>—</td><td>{num(regression.coefficients[0],9)}</td></tr>
              {regression.columns.map((name,i)=><tr key={name}><td>{name}</td><td>{num(regression.means[i],8)}</td>
                <td>{num(regression.scales[i],8)}</td><td>{num(regression.coefficients[i+1],9)}</td></tr>)}</tbody>
          </table>}
        </>}
        <p>{g?"GARCH ω "+num(g.omega,9)+" · α "+num(g.alpha,5)+" · β "+num(g.beta,5)+" · Persistence "+num(g.alpha+g.beta,5):
          "GARCH fit unavailable"}</p>
        <p>Regression uses training means and population standard deviations. Coefficients use unscaled variance as the target.</p>
      </div>
      <div>
        <table aria-label="Session inputs"><thead><tr><th>At issue</th><th>Observed</th></tr></thead>
          <tbody>
            <tr><td>RV · daily / weekly / monthly</td><td>{units(o.rv)} / {units(o.week)} / {units(o.month)}</td></tr>
            <tr><td>Index IV²T · exact / interpolated</td><td>{units(o.implied)} / {units(o.bracket_iv)}</td></tr>
            <tr><td>Implied correlation · exact / interpolated</td><td>{num(o.rho)} / {num(o.bracket_rho)}</td></tr>
            <tr><td>Correlation spread</td><td>{num(o.spread)}</td></tr>
            <tr><td>IV divergence</td><td>{num(o.divergence,6)}</td></tr>
            <tr><td>Stock return dispersion</td><td>{num(o.dispersion,6)}</td></tr>
            <tr><td>Missing options</td><td>{o.missing.join(", ")||"None"}</td></tr>
          </tbody></table>
          <p>Forecast {row.id} · Inputs {p.inputs} · Training {fit.inputs}</p>
      </div>
    </div>
  </details>;
}

type Load=(target:Settings|string)=>void;
function Results({saved,load}:{saved:Variance;load:Load}){
  const {request:r,summary,matches,formations}=saved.body;
  const [fold,setFold]=useState(1),[selected,select]=useState(7),[at,choose]=useState(79);
  const s=summary[fold],score=s.scores[selected],paired=score.paired,reference=models.indexOf(score.reference);
  const rows=matches.slice(fold*80,fold*80+80),row=rows[at],p=row.issue,o=p.observation;
  const prediction=p.estimates[selected],fit=formations[fold*4+Math.floor(at/20)];
  const firstGap=rows.findIndex(m=>m.issue.estimates[selected].reason);
  const primary=score.model===score.reference;
  return <>
    <div className="mn-c-tools">
      <div className="mn-tabs">
        {["Validation","Reserved test"].map((name,i)=><button key={name} aria-pressed={i===fold}
          onClick={()=>{setFold(i);choose(79);}}>{name}</button>)}
      </div>
      <label>Training<select aria-label="Variance training" value={r.window} onChange={e=>load({...r,window:e.target.value as Settings["window"]})}>
        <option value="rolling">Rolling · 160 sessions</option><option value="expanding">Expanding</option>
      </select></label>
      <label>Option coverage<select aria-label="Variance coverage" value={r.scenario} onChange={e=>load({...r,scenario:e.target.value as Settings["scenario"]})}>
        <option value="complete">Complete</option><option value="late">Delay SIM-01 every 8th session</option>
      </select></label>
    </div>
    <div className="mn-b-metrics mn-b-check" aria-label="Evaluation sample">
      <span>Target window · UTC<b>{date(rows[0].issue.due)} – {date(rows[79].issue.due)}</b></span>
      <span>Common dates<b>{s.common} / {s.matched}</b></span>
      <span>High / low variance<b>{s.high} / {s.common-s.high}</b></span>
      <span>Paired Δ · {labels[score.reference]} ref<b>{primary?"—":num(paired.delta)}</b></span>
      <span>95% HAC interval<b>{range(paired.hac)}</b></span>
    </div>
    <div className="mn-c-columns mn-v-panel">
      <Leaderboard summary={s} selected={selected} select={select}/>
      <section>
        <div className="mn-b-name"><strong>Next session · {labels[score.model]}</strong><em>Variance × 10⁴</em></div>
        <Path rows={rows} at={at} selected={selected} reference={reference} choose={choose}/>
        <div className="mn-v-scrub">
          <label htmlFor="mn-session">Target {date(p.due)}</label>
          <input id="mn-session" type="range" aria-label="Target observation" min={1} max={80} value={at+1} onChange={e=>choose(+e.target.value-1)}/>
          {firstGap!==-1&&<button onClick={()=>choose(firstGap)}>First gap</button>}
        </div>
        <div className="mn-b-metrics mn-b-check" aria-live="polite">
          <span>Forecast<b>{units(prediction.variance,4)}</b></span>
          <span>Realized<b>{units(row.realized,4)}</b></span>
          <span>Overnight part<b>{units(row.overnight,4)}</b></span>
          <span>QLIKE<b>{num(row.losses[selected].qlike)}</b></span>
        </div>
        <p>Issued {date(p.issued)} 10:00 UTC · {o.high?"High":"Low"} variance · {(o.coverage*100).toFixed(0)}% stock weight · {row.common?"Common date":"Outside common sample"}</p>
        {prediction.reason&&<p role="status">{reasons[prediction.reason]}. Forecast and score withheld.</p>}
        <p>{explanation[score.model]}</p>
        <div className="mn-v-pairs"><b>{paired.count} pairs · {labels[score.reference]} reference</b>
          {paired.reason?<p>{reasons[paired.reason]}. No interval reported.</p>:<>
            <p>95% circular blocks · 5 days {range(paired.block5)} · 10 days {range(paired.block10)}</p>
            <p>HAC p {num(paired.p_value)} · Adjusted upper bound {num(paired.adjusted)} · Exploratory only</p>
          </>}
          <p>Common bias {units(score.bias,4)} · High / low QLIKE {num(score.high,3)} / {num(score.low,3)}</p>
        </div>
      </section>
    </div>
    <RecordDetails row={row} selected={selected} fit={fit}/>
    <details><summary>Protocol, limitations and all target dates</summary>
      <p>Independent fictional basket · Seed 41972 · 320 weekday sessions. The selected chain supplies no prices.
        Training starts with 160 sessions. Validation and reserved testing each use 80 subsequent closes.
        All 13 models remain fixed. No model was selected on validation performance.</p>
      <p>Realized variance sums one squared overnight log return and 25 squared intraday log returns.
        Variance, MAE and bias are displayed × 10⁴. QLIKE = log(forecast variance) + realized / forecast.
        Negative paired differences favor the selected forecast on the dates when both forecasts were available.
        A high state means current variance exceeds the prior 60-session median.</p>
      <p>Intervals require at least 60 consecutive pairs and nonzero variation. HAC uses five Bartlett lags.
        Block intervals use 1,000 draws per length. BY adjustment pads the remaining comparisons with p = 1 across 96 fixed contrasts.
        A short simulated series cannot establish market performance or calibration.</p>
      <p>Protocol {saved.body.protocol} · Source {saved.body.source}</p>
      <table aria-label="All target dates">
        <thead><tr><th>Issued UTC</th><th>Due UTC</th><th>Forecast</th><th>Reference</th><th>Realized</th><th>QLIKE</th><th>Common</th></tr></thead>
        <tbody>{rows.map((m,i)=><tr key={m.id} data-active={i===at}><td>{date(m.issue.issued)}</td>
          <td>{date(m.issue.due)}</td><td>{units(m.issue.estimates[selected].variance,6)}</td>
          <td>{units(m.issue.estimates[reference].variance,6)}</td><td>{units(m.realized,6)}</td>
          <td>{num(m.losses[selected].qlike,6)}</td><td>{m.common?"Yes":"No"}</td></tr>)}</tbody>
      </table>
    </details>
  </>;
}

export function VarianceStudy({restore,close}:{restore?:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [task,setTask]=useState<{target:Settings|string}>({target:restore??defaults});
  const [{saved,error},update]=useState<{saved?:Variance;error?:string}>({});
  const load:Load=target=>{update({});setTask({target});};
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
      fetchVariance(task.target,controller.signal).then(result=>{
        if(!active)return;
        const url=new URL(window.location.href);
        url.searchParams.set("variance",result.id);
        window.history.replaceState(window.history.state,"",url);
        update({saved:result});
      }).catch(e=>{
        if(active)update({error:e instanceof Error&&e.name==="Error"?e.message:"Unavailable or inconsistent forecast study."});
      }).finally(()=>clearTimeout(timer));
    });
    return ()=>{active=false;cancelAnimationFrame(frame);controller.abort();clearTimeout(timer);};
  },[task]);
  return <dialog ref={dialog} className="mn-log mn-breadth mn-c mn-v" aria-labelledby="mn-v-title"
    onCancel={e=>{e.preventDefault();close();}}>
    <div className="mn-log-title">
      <h2 id="mn-v-title">Variance study</h2>
      <span>Synthetic walk-forward · Independent of chain · No signal · Execution disabled</span>
      {saved&&<a href={varianceExport(saved.id)} download><Download size={14}/> Export forecasts</a>}
      <button aria-label="Close variance study" onClick={close}><X size={16}/></button>
    </div>
    {error?<p role="alert">{error} <button onClick={()=>load(task.target)}>Retry variance study</button>
      <button onClick={()=>load(defaults)}>Run default study</button></p>:
      saved?<Results saved={saved} load={load}/>:<p role="status">Checking 160 forecasts against the registered protocol…</p>}
  </dialog>;
}
