import {z} from "zod";
import type {Frame} from "./monument-tape";

const hash=z.string().regex(/^[0-9a-f]{64}$/);
const instant=z.string().datetime();
const value=z.number().finite();
const positive=value.positive();
const count=value.int().min(0).max(60);
const unit=value.min(0).max(1);
const names=["rolling","ewma","drift"] as const;
const name=z.enum(names);
const steps=[5,15,30,60];
const horizon=count.refine(n=>steps.includes(n));
const triple=z.tuple([unit,unit,unit]).refine(xs=>Math.abs(xs[0]+xs[1]+xs[2]-1)<1e-12);
export const observation=z.object({
  end:instant,event:instant.nullable(),received:instant.nullable(),spot:positive.nullable(),
}).strict();
const estimate=z.object({
  model:name, mean_log:value, mean_return:value, mean_abs_log:value.min(0), mean_price:positive,
  variance:positive, sigma:positive, probabilities:triple, quantiles:z.tuple([positive,positive,positive]),
}).strict().refine(m=>m.quantiles[0]<=m.quantiles[1] && m.quantiles[1]<=m.quantiles[2] &&
  Math.abs(m.sigma**2-m.variance)<=1e-12);
export const forecast=z.object({
  id:hash,inputs:hash,origin:count,issued:instant,horizon,due:instant,available:count.max(21),
  reason:z.enum(["warmup","missing_close","zero_variance","outside_domain"]).nullable(),
  estimates:z.array(estimate).max(3),
}).strict().refine(p=>p.reason?p.estimates.length===0:p.estimates.length===3 &&
  p.available===21 && p.estimates.every((e,j)=>e.model===names[j]));
const loss=z.object({
  model:name,brier:value.min(0).max(2),qlike:value,error_log:value,covered:z.boolean(),
}).strict();
const match=z.object({
  forecast:hash, origin:count.min(21), horizon, due:instant, price:positive, actual_log:value,
  realized_variance:value.min(0), direction:z.enum(["up","down","flat"]),
  losses:z.array(loss).length(3).refine(ms=>ms.every((m,i)=>m.model===names[i])),
}).strict();
const metrics=z.object({
  model:name,horizon,eligible:count,pending:count,unmatched:count,scored:count,
  brier:value.min(0).max(2).nullable(),qlike:value.nullable(),mae_log:value.min(0).nullable(),
  coverage:unit.nullable(),bias_last_five:value.nullable(),forecast_share:triple.nullable(),actual_share:triple.nullable(),
}).strict().refine(m=>m.pending+m.unmatched+m.scored===m.eligible &&
  [m.qlike,m.mae_log,m.brier,m.coverage,m.forecast_share,m.actual_share].every(v=>(v===null)===(m.scored===0)) &&
  (m.bias_last_five===null)===(m.scored<5));
const review=z.object({
  book:hash,advance:count.refine(n=>n===0||steps.includes(n)),through:instant,
  subsequent:z.array(observation).max(60),matches:z.array(match).max(160),summary:z.array(metrics).length(12),
}).strict();
const response=z.object({
  version:z.literal(1),classification:z.literal("synthetic-replay"),execution:z.literal("disabled"),
  signal:z.literal("NO SIGNAL"),source:hash,id:hash,book:hash,
  request:z.object({tape:hash,minute:count.min(1),gap:z.boolean()}).strict(),
  as_of:instant,band:z.literal(.0005),decay:z.literal(.94),window:z.literal(20),
  current:z.array(forecast).length(4),history:z.array(observation).max(60),review:review.nullable(),
}).strict();

export type ForecastView=z.infer<typeof response>;
export type Task={gap:boolean}|{id:string}|{book:string;advance:number};
export const modelNames=["Rolling","EWMA","Drift + EWMA"];
const base="/integrations/engine/api/research/monument/forecasts";
export const forecastExport=(id:string)=>base+"/"+hash.parse(id)+"/export";

export function parseForecast(raw:unknown,frame:Frame,task:Task){
  const f=response.parse(raw), r=f.review, minute=frame.minute;
  const invalid=()=>{throw new Error("Forecast does not match this replay or clock.");};
  if(f.request.tape!==frame.id || f.request.minute!==minute || f.as_of!==frame.cutoff ||
    f.history.length!==minute || (r?r.book!==f.book || f.id===f.book:f.book!==f.id) ||
    ("gap" in task && (r || task.gap!==f.request.gap)) || ("id" in task && task.id!==f.id) ||
    ("book" in task && (f.book!==task.book || task.advance!==r?.advance)))invalid();
  const start=Date.parse(frame.model.start);
  const time=(i:number)=>start+i*60000;
  const rows=f.history.concat(r?.subsequent??[]);
  rows.forEach((row,j)=>{
    const end=time(j+1);
    const absent=f.request.gap && j===16;
    if(Date.parse(row.end)!==end || (row.spot===null)!==absent ||
      (absent ? row.event!==null || row.received!==null :
        !row.event || !row.received || Date.parse(row.event)!==end-15000 ||
        Date.parse(row.received)<end-15000 || Date.parse(row.received)>end))invalid();
    if(j<minute && !absent){
      const spot=frame.minutes[j].spot;
      if(row.spot!==spot?.last || row.event!==spot?.last_event || row.received!==spot?.received)invalid();
    }
  });
  const available=Math.min(21,minute-(f.request.gap && minute>=17?17:0));
  if(new Set(f.current.map(p=>p.id)).size!==4)invalid();
  f.current.forEach((p,i)=>{
    if(p.issued!==f.as_of || p.origin!==minute || p.horizon!==steps[i] || p.inputs!==f.current[0].inputs ||
      Date.parse(p.due)!==time(minute+p.horizon) || p.available!==available ||
      (available<21 && p.reason!==(f.request.gap && minute>=17?"missing_close":"warmup")))invalid();
  });
  if(r){
    if(r.subsequent.length!==r.advance || Date.parse(r.through)!==time(rows.length))invalid();
    const matched=new Set<string>(), ids=new Set<string>();
    for(const m of r.matches){
      const key=m.origin+"/"+m.horizon;
      if(m.origin>minute || m.origin+m.horizon>rows.length || Date.parse(m.due)!==time(m.origin+m.horizon) ||
        m.price!==rows[m.origin+m.horizon-1]?.spot || (f.request.gap && m.origin<38) ||
        ids.has(m.forecast) || matched.has(key))invalid();
      ids.add(m.forecast);
      matched.add(key);
    }
    r.summary.forEach((s,i)=>{
      const h=steps[Math.floor(i/3)];
      if(s.model!==names[i%3] || s.horizon!==h || s.scored!==r.matches.filter(m=>m.horizon===h).length)invalid();
    });
    f.current.forEach(p=>{
      const link=r.matches.find(m=>m.origin===minute && m.horizon===p.horizon);
      if(!p.reason && p.horizon<=r.advance ? link?.forecast!==p.id : !!link)invalid();
    });
  }
  return f;
}

export async function fetchForecast(frame:Frame,task:Task,signal:AbortSignal){
  const url="gap" in task?base:"id" in task?base+"/"+hash.parse(task.id):base+"/"+hash.parse(task.book)+"/reviews";
  const body="gap" in task?{tape:frame.id,minute:frame.minute,gap:task.gap}:"book" in task?{advance:task.advance}:null;
  const res=await fetch(url,{signal,cache:"no-store",...(body?{
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),
  }:{})});
  if(res.status===404)throw new Error("The forecast or its source is missing in this local profile.");
  if(!res.ok)throw new Error("Check the local engine, source version and replay.");
  return parseForecast(await res.json(),frame,task);
}
