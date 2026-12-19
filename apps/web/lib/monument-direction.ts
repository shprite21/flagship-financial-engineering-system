import {z} from "zod";

export const arms=["zero","frequency","mean","momentum","historical","ewma","iv","M0","M1","M2","M3","M4","M5","M6",
  "IO","no_future","no_option","no_equity","no_stock_future"] as const;
const name=z.enum(arms),num=z.number().finite(),count=num.int().nonnegative(),money=num.int(),opt=num.nullable();
const probability=num.min(0).max(1),triple=z.tuple([num,num,num]),amounts=z.tuple([money,money,money]);
const dist=z.tuple([probability,probability,probability]).refine(p=>Math.abs(p[0]+p[1]+p[2]-1)<1e-12);
const key=z.string().regex(/^[a-f0-9]{64}$/),time=z.string().datetime(),split=z.enum(["validation","reserved"]);
const side=z.enum(["CE","PE"]);
const selection=z.object({window:z.enum(["rolling","expanding"]),scenario:z.enum(["complete","late"])}).strict();
const fit=z.object({model:name,columns:z.array(z.string()),samples:count,means:z.array(num),scales:z.array(num.positive()),
  coefficients:z.array(triple),strongest_pair:z.tuple([z.string(),z.string()]).nullable(),correlation:opt,
  reason:z.enum(["constant_feature","solver_failed","insufficient_training"]).nullable()}).strict()
  .refine(f=>f.reason?f.coefficients.length===0:f.samples>=60&&f.columns.length===f.means.length&&
    f.scales.length===f.columns.length&&f.coefficients.length===f.columns.length+1&&!!f.strongest_pair);
const training=z.object({first:count,last:count,through:time,inputs:key,frequency:dist,fits:z.array(fit).length(12)}).strict();
const fields=z.object({gap:num,intraday:num,range:num.nonnegative(),five:num,basis:num,iv:num.positive(),
  pcr:num.nonnegative(),breadth:num,activity:num,stock_basis:opt,stock_iv:opt,wide_five:num,wide_breadth:num}).strict();
const origin=z.object({number:count,end:time,close:num.positive(),outcome:count.max(2),change:num,wide:z.boolean(),fields}).strict();
const estimate=z.object({model:name,probabilities:dist.nullable(),terms:z.array(num),
  reason:z.enum(["constant_feature","solver_failed","insufficient_training","missing_feature","zero_variance"]).nullable()}).strict();
const issue=z.object({source:key,protocol:key,inputs:key,training:key,origin,due:time,estimates:z.array(estimate).length(19)}).strict();
const price=z.object({side,fair:num.nonnegative(),ask_paise:amounts,intrinsic_paise:count,gross_paise:money,net_paise:amounts,
  reason:z.enum(["depth","budget"]).nullable()}).strict();
const loss=z.object({model:name,brier:num.min(0).max(2).nullable(),side:side.nullable()}).strict();
const row=z.object({id:key,issue,split,opening_time:time,opening:num.positive(),close:num.positive(),depth:count,
  actual:count.max(2),common:z.boolean(),options:z.tuple([price,price]),losses:z.array(loss).length(19)}).strict();
const interval=z.tuple([num,num]).refine(([a,b])=>a<=b).nullable();
const paired=z.object({count:count.max(80),delta:opt,hac:interval,block5:interval,block10:interval,p_value:probability.nullable(),
  adjusted:probability.nullable(),reason:z.enum(["benchmark","short_sample","no_variation","nonconsecutive"]).nullable()}).strict()
  .refine(p=>[p.hac,p.block5,p.block10,p.p_value,p.adjusted].every(v=>(v===null)===(p.reason!==null))&&
    (p.delta===null)===(p.count===0)&&(p.reason!==null||p.count>=60&&p.adjusted!>=p.p_value!));
const bin=z.object({count,predicted:probability.nullable(),observed:probability.nullable()}).strict()
  .refine(b=>(b.count===0)===(b.predicted===null)&&(b.count===0)===(b.observed===null));
const score=z.object({model:name,eligible:count,available:opt,brier:opt,paired,wide:opt,narrow:opt,first:opt,second:opt,
  forecast:dist.nullable(),calibration:z.array(bin).length(3),abstained:count,excluded:count,cases:count,
  gross_paise:money.nullable(),net_paise:amounts.nullable()}).strict();
const summary=z.object({split,common:count.max(80),wide:count,observed:dist.nullable(),scores:z.array(score).length(19)}).strict();
const view=z.object({id:key,body:z.object({version:z.literal(1),execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),
  classification:z.literal("synthetic-direction"),source:key,protocol:key,request:selection,training:z.array(training).length(8),
  matches:z.array(row).length(160),summary:z.tuple([summary,summary])}).strict()}).strict();
export type Direction=z.infer<typeof view>;
export type DirectionRow=z.infer<typeof row>;
export type Selection=z.infer<typeof selection>;
export const initial:Selection={window:"rolling",scenario:"complete"};
const base="/integrations/engine/api/research/monument/direction";
export const directionExport=(id:string)=>base+"/"+key.parse(id)+"/export";
const close=(n:number)=>Date.UTC(2025,8,1+Math.floor((n-1)/5)*7+(n-1)%5,10);
function invalid():never{throw Error("The forecast dates, inputs or results disagree.");}

export function parseDirection(raw:unknown,task:Selection|string){
  const saved=view.parse(raw);
  const {matches,request:r,protocol,source,summary,training}=saved.body;
  if((typeof task==="string"?saved.id!==task:r.window!==task.window||r.scenario!==task.scenario)||
    new Set(matches.map(m=>m.id)).size!==160||new Set(matches.map(m=>m.issue.inputs)).size!==160)invalid();
  for(const [i,t] of training.entries()){
    if(t.first!==(r.window==="rolling"?1+i*20:1)||t.last!==160+i*20||t.through!==matches[i*20].issue.origin.end||
      t.fits.some((f,j)=>f.model!==arms[j+7]||f.samples>t.last-t.first-21))invalid();
  }
  for(const [i,m] of matches.entries()){
    const p=m.issue,o=p.origin,n=160+i,late=r.scenario==="late",t=training[Math.floor(i/20)];
    if(o.number!==n||Date.parse(o.end)!==close(n)||Date.parse(p.due)!==close(n+1)||
      Date.parse(m.opening_time)!==close(n+1)-375*60000||m.split!==(i<80?"validation":"reserved")||
      (i<159&&(m.close!==matches[i+1].issue.origin.close||m.actual!==matches[i+1].issue.origin.outcome))||
      p.training!==matches[i-i%20].issue.training||p.protocol!==protocol||p.source!==source||
      (o.fields.stock_basis===null)!==(late&&n%13===0)||(o.fields.stock_iv===null)!==(late&&n%8===0)||
      m.common!==p.estimates.every(e=>e.probabilities!==null)||m.options[0].side!=="CE"||m.options[1].side!=="PE")invalid();
    for(const [j,e] of p.estimates.entries()){
      const l=m.losses[j],f=t.fits[j-7];
      if(e.model!==arms[j]||l.model!==e.model||(e.reason!==null)!==(e.probabilities===null)||
        (l.brier===null)!==(e.probabilities===null)||(!e.probabilities&&l.side!==null)||
        e.terms.length!==(f&&e.probabilities?f.columns.length+1:0)||
        (f&&e.probabilities&&(f.reason||f.columns.some(c=>o.fields[c as keyof typeof o.fields]==null))))invalid();
    }
  }
  for(const [i,s] of summary.entries()){
    const rows=matches.slice(i*80,i*80+80),shared=rows.filter(m=>m.common);
    if(s.split!==rows[0].split||s.common!==shared.length||s.wide!==shared.filter(m=>m.issue.origin.wide).length||
       (s.observed===null)!==!s.common)invalid();
    for(const [j,a] of s.scores.entries()){
      const eligible=rows.filter(m=>m.losses[j].brier!==null),pairs=eligible.filter(m=>m.losses[7].brier!==null);
      if(a.model!==arms[j]||a.eligible!==eligible.length||(a.available===null)!==!a.eligible||
        a.paired.count!==pairs.length||a.abstained+a.excluded+a.cases!==s.common||
        a.calibration.reduce((k,b)=>k+b.count,0)!==s.common||
        [a.forecast,a.brier,a.net_paise,a.gross_paise].some(v=>(v===null)!==!s.common)||
        (!a.paired.reason&&pairs.some((m,k)=>k>0&&pairs[k-1].issue.due!==m.issue.origin.end))||
        (s.common&&Math.abs(shared.reduce((total,m)=>total+m.losses[j].brier!,0)/s.common-a.brier!)>1e-10))invalid();
    }
  }
  return saved;
}

export async function directionStudy(target:Selection|string,signal:AbortSignal){
  const response=typeof target==="string"?await fetch(base+"/"+key.parse(target),{signal,cache:"no-store"}):
    await fetch(base,{method:"POST",body:JSON.stringify(selection.parse(target)),headers:{"Content-Type":"application/json"},
      signal,cache:"no-store"});
  if(response.status===404)throw Error("Study unavailable in this local profile.");
  if(!response.ok)throw Error("Check local storage and the direction model version.");
  return parseDirection(await response.json(),target);
}
