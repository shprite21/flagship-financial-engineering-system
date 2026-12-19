import { z } from "zod";
import type { Snapshot } from "./monument";

const hash=z.string().regex(/^[0-9a-f]{64}$/);
const utc=z.string().datetime();
const name=z.string().regex(/^[A-Z0-9._:-]{1,72}$/);
const num=z.number().finite(),count=num.int().nonnegative(),unit=num.min(0).max(1);
const signed=num.min(-1).max(1);
const print=z.object({sequence:count.min(1).max(20),event:utc,received:utc,price:num.positive(),
  quantity:count.positive()}).strict();
const member=z.object({symbol:name,sector:name,valid_from:utc,valid_until:utc,known:utc,
  float_shares:count.positive(),start_price:num.positive(),cash_per_share:num.nonnegative(),
  prints:z.array(print).max(20)}).strict();
const universe=z.object({cutoff:utc,index_start:num.positive(),index_end:num.positive(),
  members:z.array(member).length(50)}).strict();
const row=z.object({
  symbol:name,sector:name,source:hash,weight:unit.positive(),start:num.positive(),cash:num.nonnegative(),
  last:num.positive().nullable(),change:num.nullable(),contribution:num.nullable(),volume:count.positive().nullable(),
  relative_volume:num.positive().nullable(),vwap:num.positive().nullable(),mean_close:num.positive().nullable(),
  above_vwap:z.boolean().nullable(),above_mean:z.boolean().nullable(),high:z.boolean().nullable(),low:z.boolean().nullable(),
  reason:z.enum(["missing_prior","missing_trade"]).nullable(),
}).strict().refine(r=>[r.last,r.change,r.contribution,r.volume,r.relative_volume,r.vwap,r.mean_close,
  r.above_vwap,r.above_mean,r.high,r.low].every(x=>(x===null)===(r.reason!==null)));
const counts={advances:count,declines:count,unchanged:count,covered:unit,contribution:num};
const group=z.object({...counts,name,expected:count.positive(),observed:count,weight:unit.positive(),
  ratio:num.nonnegative().nullable(),net_fraction:signed.nullable(),weighted_net:signed.nullable(),
  equal_return:num.nullable(),weighted_return:num.nullable(),dispersion:num.nonnegative().nullable(),
  weighted_dispersion:num.nonnegative().nullable(),above_vwap:unit.nullable(),above_mean:unit.nullable(),
  highs:count.nullable(),lows:count.nullable(),relative_volume:num.positive().nullable(),
}).strict().refine(g=>g.observed===g.advances+g.declines+g.unchanged && g.observed<=g.expected &&
  g.covered<=g.weight && (g.ratio===null)===(g.declines===0||g.observed!==g.expected) &&
  [g.net_fraction,g.weighted_net,g.equal_return,g.weighted_return,g.dispersion,g.weighted_dispersion,
    g.above_vwap,g.above_mean,g.highs,g.lows,g.relative_volume].every(n=>(n===null)===(g.observed<g.expected)));
const result=z.object({
  start:utc,end:utc,index_return:num,members:z.array(row).length(50),sectors:z.array(group).length(5),
  total:group,history:z.array(z.object({...counts,end:utc}).strict()).length(5),
  unobserved_weight:unit,residual:num,cash_yield:num.nonnegative(),weight_hhi:unit,
  top_eight_weight:unit,top_eight_gross_share:unit.nullable(),
  participation:z.enum(["confirms","contradicts","mixed","incomplete"]),
}).strict();
const experiment=z.object({shape:z.enum(["broad","concentrated"]),inputs:universe,result}).strict();
const view=z.object({id:hash,body:z.object({version:z.literal(1),classification:z.literal("synthetic-breadth"),
  execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),source:hash,
  request:z.object({anchor:hash,late:z.boolean()}).strict(),cases:z.tuple([experiment,experiment])}).strict()}).strict();

export type Breadth=z.infer<typeof view>;
export type Experiment=z.infer<typeof experiment>;
export type MemberRow=z.infer<typeof row>;
export type RatioGroup=z.infer<typeof group>;
const base="/integrations/engine/api/research/monument/breadth";
export const breadthExport=(key:string)=>base+"/"+hash.parse(key)+"/export";

export function parseBreadth(raw:unknown,anchor:Snapshot,task:string|boolean){
  const parsed=view.parse(raw);
  const {request,cases}=parsed.body;
  const bad=()=>{throw new Error("Breadth does not match this snapshot or reporting window.");};
  if(!anchor.chain.analysis_ready||request.anchor!==anchor.id||
    (typeof task==="string"?parsed.id!==task:request.late!==task))bad();
  const end=Date.parse(anchor.chain.cutoff),start=end-300000;
  for(const [i,c] of cases.entries()){
    const {inputs:u,result:r}=c,t=r.total;
    if(c.shape!==(i?"concentrated":"broad")||u.cutoff!==anchor.chain.cutoff||r.end!==u.cutoff||
      Date.parse(r.start)!==start || u.index_end!==anchor.chain.spot.value || u.index_start!==cases[0].inputs.index_start ||
      new Set(u.members.map(m=>m.symbol)).size!==50 || new Set(r.sectors.map(g=>g.name)).size!==5 ||
      t.name!=="ALL"||t.expected!==50||t.observed!==(request.late?49:50)||
      (r.participation==="incomplete")!==request.late || Math.abs(t.covered+r.unobserved_weight-1)>1e-12 ||
      Math.abs(t.contribution+r.residual-r.index_return)>1e-12 ||
      r.history.some((h,j)=>Date.parse(h.end)!==start+60000*(j+1)) ||
      r.history[4].covered!==t.covered || r.history[4].contribution!==t.contribution)bad();
    for(const [j,m] of u.members.entries()){
      const v=r.members[j], other=cases[0].inputs.members[j],late=request.late&&j===0;
      if(m.symbol!==v.symbol||m.sector!==v.sector||m.start_price!==v.start||m.symbol!==other.symbol||
        m.sector!==other.sector||m.float_shares!==other.float_shares||m.start_price!==other.start_price||
        Date.parse(m.known)>start||Date.parse(m.valid_from)>start||Date.parse(m.valid_until)<=end||
        m.prints.length!==(late?19:20)||v.reason!==(late?"missing_trade":null)||
        m.prints[9].price!==m.start_price||(!late&&m.prints[19].price!==v.last)||
        m.prints.some((p,k)=>p.sequence!==k+1||Date.parse(p.event)!==end-600000+30000*(k+1)-1000||
          Date.parse(p.received)<Date.parse(p.event)||Date.parse(p.received)>(k<10?start:end)))bad();
    }
    for(const g of [t,...r.sectors]){
      const rows=r.members.filter(m=>g===t||m.sector===g.name);
      if(rows.length!==g.expected||rows.filter(m=>!m.reason).length!==g.observed ||
        rows.filter(m=>m.change!==null&&m.change>0).length!==g.advances ||
        rows.filter(m=>m.change!==null&&m.change<0).length!==g.declines ||
        Math.abs(rows.reduce((sum,m)=>sum+(m.contribution??0),0)-g.contribution)>1e-12)bad();
    }
  }
  return parsed;
}

export async function fetchBreadth(anchor:Snapshot,task:string|boolean,signal:AbortSignal){
  const response=typeof task==="string"?await fetch(base+"/"+hash.parse(task),{cache:"no-store",signal}):
    await fetch(base,{method:"POST",headers:{"Content-Type":"application/json"},cache:"no-store",
      body:JSON.stringify({anchor:anchor.id,late:task}),signal});
  if(response.status===404)throw new Error("Breadth evidence is missing from this local profile.");
  if(!response.ok)throw new Error("Check the saved chain and local calculation version.");
  return parseBreadth(await response.json(),anchor,task);
}
