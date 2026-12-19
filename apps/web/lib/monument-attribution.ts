import {z} from "zod";
import type {ForecastView} from "./monument-forecast";

export const defaults={weights:[25,25,20,15,15],example:[80,70,30,60,50]};
export const names=["Momentum","Breadth","Options positioning","Futures positioning","Sector strength"];
const hash=z.string().regex(/^[a-f0-9]{64}$/);
const n=z.number().finite();
const unit=n.min(0).max(1);
const signed=n.min(-1).max(1);
const date=z.string().datetime();
const input=z.object({
  weights:z.array(n.int().min(0).max(100)).length(5).refine(xs=>xs.some(x=>x>0)),
  example:z.array(n.int().min(-100).max(100).nullable()).length(5),
}).strict();
export type Settings=z.infer<typeof input>;
const term=z.object({name:z.string(),value:signed.nullable(),missing:z.string().min(1).nullable(),
  weight:unit,contribution:signed.nullable()}).strict();
const composite=z.object({
  terms:z.array(term).length(5),coverage:unit,score:signed.nullable(),agreement:unit.nullable(),
  adjusted:signed.nullable(),band:z.enum(["unavailable","positive","negative","mixed"]),
}).strict().refine(c=>{
  const complete=c.terms.every(t=>t.missing===null);
  return c.terms.every((t,i)=>t.name===names[i] && (t.value===null)===(t.missing!==null) &&
    (t.contribution===null)===(t.missing!==null)) && (c.band==="unavailable")!==complete &&
    [c.score,c.agreement,c.adjusted].every(v=>(v!==null)===complete);
});
const row=z.object({
  inputs:hash,end:date,prior_end:date.nullable(),available:n.int().min(0).max(26),
  simple:n.nullable(),change:n.nullable(),slope:n.nullable(),scale:n.positive().nullable(),
  momentum:signed.nullable(),reason:z.enum(["warmup","missing_close","zero_variance","outside_domain"]).nullable(),
}).strict();
const result=z.object({id:hash,body:z.object({
  version:z.literal(1),source:hash,classification:z.literal("synthetic-diagnostic"),
  signal:z.literal("NO SIGNAL"),execution:z.literal("disabled"),threshold:z.literal(.2),
  request:input.extend({book:hash}),as_of:date,
  catalogue:z.array(z.object({name:z.string(),equation:z.string(),units:z.string(),closes:n.int()}).strict()).length(5),
  history:z.array(row).min(1).max(60),replay:composite,illustrative:composite,
}).strict()}).strict();
export type Attribution=z.infer<typeof result>;

export function parseAttribution(raw:unknown,book:ForecastView,target:Settings|string){
  const saved=result.parse(raw), b=saved.body, req=b.request;
  const last=b.history.at(-1)!;
  const weights=req.weights.reduce((a,x)=>a+x,0);
  if(b.as_of!==book.as_of || req.book!==book.book || b.history.length!==book.history.length ||
    (typeof target==="string"?saved.id!==target:
      req.weights.some((w,i)=>w!==target.weights[i]||req.example[i]!==target.example[i])) ||
    b.history.some((r,i)=>r.end!==book.history[i].end || r.prior_end!==(book.history[i-5]?.end??null) ||
      [r.simple,r.change,r.slope].some(x=>(x===null)!==(r.available<6)) ||
      (r.reason===null)!==(r.momentum!==null) || (r.reason===null)!==(r.scale!==null) ||
      r.available>Math.min(i+1,26) || (r.reason===null && r.available!==26)) ||
    b.replay.score!==null || b.replay.terms.some((t,i)=>t.value!==(i===0?last.momentum:null)) ||
    b.illustrative.terms.some((t,i)=>t.value!==(req.example[i]===null?null:req.example[i]!/100)) ||
    [b.replay,b.illustrative].some(c=>c.terms.some((t,i)=>Math.abs(t.weight-req.weights[i]/weights)>1e-12))){
    throw new Error("Attribution does not match the frozen inputs.");
  }
  return saved;
}

const base="/integrations/engine/api/research/monument/attributions";
export const attributionExport=(key:string)=>base+"/"+hash.parse(key)+"/export";
export async function fetchAttribution(book:ForecastView,target:Settings|string,signal:AbortSignal){
  const res=typeof target==="string" ? await fetch(attributionExport(target),{cache:"no-store",signal}) :
    await fetch(base,{method:"POST",headers:{"Content-Type":"application/json"},cache:"no-store",signal,
      body:JSON.stringify({...input.parse(target),book:book.book})});
  if(!res.ok)throw new Error("Check the saved book and local engine version.");
  return parseAttribution(await res.json(),book,target);
}
