import { z } from "zod";
import type { Frame } from "./monument-tape";

const key=z.string().regex(/^[a-f0-9]{64}$/);
const utc=z.string().datetime();
const number=z.number().finite();
const maybe=number.nullable();
const count=number.int().nonnegative();
const ratio=number.min(0).max(1).nullable();
const scenario=z.enum(["normal","surge","late","reset"]);
const selection=z.object({tape:key,minute:count.min(1).max(60),scenario}).strict();
const move=z.object({
  minutes:count,origin:utc.nullable(),simple:maybe,change:maybe,slope:maybe,r2:ratio,
  scale:number.positive().nullable(),score:number.min(-1).max(1).nullable(),
  reason:z.enum(["warmup","zero_variance","outside_domain"]).nullable(),
}).strict();
const strength=z.object({
  tr:number.nonnegative(),atr14:maybe,ema20_gap:maybe,twap_gap:number,rsi14:number.min(0).max(100).nullable(),
  parkinson:maybe,width_ratio:maybe,breakout:z.enum(["above","below","inside"]).nullable(),lag1:maybe,
  skew:maybe,excess:maybe,persistence:ratio,reversals:count.max(19).nullable(),intraday:number,opening_gap:number,
  day_high:number,day_low:number,opening_high:maybe,opening_low:maybe,moves:z.array(move).length(4),
}).strict();
const levels=z.object({pivot:number,support:z.array(number).length(3),resistance:z.array(number).length(3)}).strict();
const volume=z.object({
  lots:count.nullable(),expected:number.nonnegative().nullable(),relative:number.nonnegative().nullable(),
  z:maybe,percentile:ratio,reason:z.enum(["warmup","missing_counter","counter_reset","zero_expected","short_history","no_variation"]).nullable(),
}).strict().refine(v=>v.reason===null?
  [v.lots,v.expected,v.relative,v.z,v.percentile].every(n=>n!==null) && !!v.expected:
  v.reason==="no_variation"?v.z===null&&v.relative!==null:v.relative===null&&v.z===null);
const activity=z.object({
  stream:z.enum(["future","CE","PE"]),one:volume,five:volume,acceleration:number.int().nullable(),
  vwap:number.positive().nullable(),oi:count.nullable(),oi_change:number.int().nullable(),
  joint:z.string().regex(/^(up|down|flat) \/ (up|down|flat)$/).nullable(),
}).strict();
const delta=number.min(-1).max(1).nullable();
const premium=z.object({
  side:z.enum(["CE","PE"]),last:number.positive().nullable(),change:maybe,simple:maybe,acceleration:maybe,
  delta,absolute_delta:ratio,gamma:number.nonnegative().nullable(),prior_delta:delta,residual:maybe,equivalent:maybe,
  reason:z.enum(["warmup","price_gap","prior_gap","small_delta"]).nullable(),
}).strict();
const observation=z.object({
  minute:count,end:utc,received:utc,inputs:key,spot:strength,future:strength,basis:number,basis_change:maybe,
  annual_basis:number,activity:z.array(activity).length(3),premiums:z.array(premium).length(2),
  confirmation:z.enum(["warmup","price_unavailable","activity_unavailable","mixed","thin","positive","negative"]),
}).strict();
const label=z.string().min(1).max(320);
const feature=z.object({key:label,inputs:label,lookback:label,units:label,equation:label,missing:label}).strict();
const view=z.object({id:key,body:z.object({
  version:z.literal(1),classification:z.literal("synthetic-activity"),signal:z.literal("NO SIGNAL"),
  execution:z.literal("disabled"),source:key,request:selection,as_of:utc,anchor:key,
  model:z.record(z.string(),z.union([number,z.string()])),spot_levels:levels,future_levels:levels,
  catalogue:z.array(feature).length(19),history:z.array(observation).min(1).max(60),
}).strict()}).strict();

export type ActivityScenario=z.infer<typeof scenario>;
export type MomentumView=z.infer<typeof view>;
export type MomentumTask={id:string}|{scenario:ActivityScenario};
export const horizons=[1,5,15,30];

export function parseMomentum(raw:unknown,frame:Frame,task:MomentumTask){
  const result=view.parse(raw),b=result.body;
  const invalid=()=>{throw new Error("Momentum data do not match the selected chart and time.");};
  if(b.anchor!==frame.request.anchor||b.request.tape!==frame.id||b.as_of!==frame.cutoff||
    b.request.minute!==frame.minute||b.history.length!==frame.minute||
    Object.keys(b.model).length!==Object.keys(frame.model).length||
    Object.entries(frame.model).some(([k,v])=>b.model[k]!==v)||
    ("id" in task?result.id!==task.id:b.request.scenario!==task.scenario))invalid();
  const gaps=[false,false,false];
  b.history.forEach((r,i)=>{
    const bar=frame.minutes[i],n=i+1;
    if(!bar||r.minute!==n||r.end!==bar.end||!bar.spot||!bar.future||
       Date.parse(r.received)>Date.parse(r.end)||Date.parse(r.received)<Date.parse(bar.end)-15000||
       (r.basis_change===null)!==(i===0)||(r.confirmation==="warmup")!==(n<26))invalid();
    for(const s of [r.spot,r.future]){
      if((s.atr14===null)!==(n<14)||(s.rsi14===null)!==(n<15)||(s.ema20_gap===null)!==(n<20)||
         (s.opening_high===null)!==(n<15)||(s.opening_low===null)!==(n<15)||s.day_low>s.day_high)invalid();
      s.moves.forEach((v,j)=>{
        const h=horizons[j];
        if(v.minutes!==h||v.origin!==(frame.minutes[i-h]?.spot?.last_event??null)||
          [v.change,v.simple,v.slope].some(x=>(x===null)!==(i<h))||
          (v.reason==="warmup")!==(i<h+20)||(v.score===null)!==(v.reason!==null)||
          (v.scale===null)!==(v.score===null))invalid();
      });
    }
    r.premiums.forEach((p,j)=>{
      if(p.side!==["CE","PE"][j]||p.last!==(bar[p.side]?.last??null)||
        (p.last===null)!==(p.reason==="price_gap")||(p.equivalent===null)!==(p.reason!==null)||
        p.prior_delta!==(b.history[i-1]?.premiums[j].delta??null))invalid();
    });
    r.activity.forEach((a,j)=>{
      const missed=j===0?b.request.scenario==="late":frame.model.latency==="delayed"&&frame.model.selected===a.stream;
      const reset=j===0&&b.request.scenario==="reset";
      if(a.stream!==["future","CE","PE"][j])invalid();
      for(const [w,vol] of [[1,a.one],[5,a.five]] as const){
        const expected=n<w?"warmup":missed&&n>=17&&n<=17+w?"missing_counter":
          reset&&n>=17&&n<17+w?"counter_reset":null;
        if(vol.reason!==expected||(vol.lots===null)!==(expected!==null))invalid();
      }
      if(a.one.lots===null)gaps[j]=true;
      if((a.vwap===null)!==gaps[j])invalid();
    });
  });
  return result;
}

const base="/integrations/engine/api/research/monument/momentum";
export const momentumExport=(id:string)=>base+"/"+key.parse(id)+"/export";
export async function fetchMomentum(frame:Frame,task:MomentumTask,signal:AbortSignal){
  const options={signal,cache:"no-store" as const};
  const response="id" in task?await fetch(base+"/"+key.parse(task.id),options):
    await fetch(base,{...options,method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify(selection.parse({tape:frame.id,minute:frame.minute,scenario:task.scenario}))});
  if(response.status===404)throw new Error("This study is missing from the local profile.");
  if(!response.ok)throw new Error("Cannot open momentum. Check the local engine and source version.");
  return parseMomentum(await response.json(),frame,task);
}
