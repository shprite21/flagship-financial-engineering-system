import {z} from "zod";

export const models=["last","historical","ewma","garch","har","iv","har_iv","regime","correlation","spread","divergence","joint","bracket"] as const;
export type Model=typeof models[number];
const name=z.enum(models);
const hash=z.string().regex(/^[a-f0-9]{64}$/), instant=z.string().datetime();
const n=z.number().finite(),positive=n.positive(),count=n.int().nonnegative(),opt=n.nullable();
const split=z.enum(["validation","reserved"]);
const request=z.object({window:z.enum(["rolling","expanding"]),scenario:z.enum(["complete","late"])}).strict();
const range=z.tuple([n,n]).refine(([a,b])=>a<=b).nullable();
const paired=z.object({count:count.max(80),delta:opt,reason:z.enum(["benchmark","short_sample","nonconsecutive","no_variation"]).nullable(),
  hac:range,p_value:n.min(0).max(1).nullable(),adjusted:n.min(0).max(1).nullable(),block5:range,block10:range}).strict()
  .refine(p=>[p.hac,p.block5,p.block10,p.p_value,p.adjusted].every(x=>(x===null)===(p.reason!==null))&&
    (p.reason!==null||(p.count>=60&&p.adjusted!>=p.p_value!))&&(p.delta===null)===(p.count===0));
const score=z.object({model:name,reference:name,eligible:count,available_qlike:opt,common:count,
  qlike:opt,bias:opt,mae:opt,high:opt,low:opt,paired}).strict();
const summary=z.object({split,matched:z.literal(80),common:count.max(80),high:count.max(80),scores:z.array(score).length(13)}).strict();
const fit=z.object({model:name,samples:count,columns:z.array(z.string()),means:z.array(n),scales:z.array(positive),
  coefficients:z.array(n),residual_rmse:opt,condition:opt,reason:z.enum(["constant_feature","insufficient_history","singular_design","solver_failure"]).nullable()}).strict()
  .refine(f=>f.reason?f.coefficients.length===0:f.samples>=60&&f.columns.length===f.scales.length&&
    f.scales.length===f.means.length&&f.coefficients.length===f.scales.length+1&&f.condition!==null&&f.residual_rmse!==null);
const garch=z.object({omega:positive,alpha:n.nonnegative(),beta:n.nonnegative(),next_variance:positive,target:positive,
  formation_qlike:n}).strict().refine(g=>g.alpha+g.beta<1);
const formation=z.object({first:count,last:count,through:instant,inputs:hash,garch:garch.nullable(),
  garch_failure:z.literal("garch_fit_failed").nullable(),fits:z.array(fit).length(8)}).strict();
const observation=z.object({number:count,end:instant,rv:positive,overnight:n.nonnegative(),squared:n.nonnegative(),
  dispersion:n.nonnegative(),week:positive,month:positive,high:z.boolean(),missing:z.array(z.string()),
  coverage:n.min(0).max(1),implied:positive,rho:opt,spread:opt,divergence:opt,bracket_iv:opt,
  bracket_rho:opt,bracket_spread:opt,bracket_divergence:opt}).strict();
const estimate=z.object({model:name,variance:positive.nullable(),sigma:positive.nullable(),reason:z.enum(["outside_variance_domain",
  "missing_feature","constant_feature","insufficient_history","singular_design","solver_failure","garch_fit_failed"]).nullable()}).strict()
  .refine(e=>e.reason?e.variance===null&&e.sigma===null:e.sigma!==null&&e.variance!==null&&Math.abs(e.sigma**2-e.variance)<1e-12);
const issue=z.object({protocol:hash,source:hash,inputs:hash,formation:hash,issued:instant,due:instant,observation,
  estimates:z.array(estimate).length(13)}).strict();
const match=z.object({id:hash,issue,split,realized:positive,overnight:n.nonnegative(),common:z.boolean(),
  losses:z.array(z.object({model:name,qlike:opt,error:opt}).strict()).length(13)}).strict();
const view=z.object({id:hash,body:z.object({version:z.literal(1),execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),
  classification:z.literal("synthetic-walk-forward"),source:hash,protocol:hash,request,formations:z.array(formation).length(8),
  matches:z.array(match).length(160),summary:z.tuple([summary,summary])}).strict()}).strict();
export type Variance=z.infer<typeof view>;
export type Settings=z.infer<typeof request>;
export type Match=z.infer<typeof match>;
export type FitWindow=z.infer<typeof formation>;
export type Summary=z.infer<typeof summary>;
export const defaults:Settings={window:"rolling",scenario:"complete"};
const base="/integrations/engine/api/research/monument/variance";
export const varianceExport=(key:string)=>base+"/"+hash.parse(key)+"/export";
const regression=["har","har_iv","regime","correlation","spread","divergence","joint","bracket"];
const day=(i:number)=>Date.UTC(2025,8,1+Math.floor((i-1)/5)*7+(i-1)%5,10);
function invalid():never{throw Error("The forecast clocks, scores or selection do not match.");}

export function parseVariance(raw:unknown,task:Settings|string){
  const saved=view.parse(raw);
  const {request:r,formations,matches,summary,protocol,source}=saved.body;
  if((typeof task==="string"?task!==saved.id:r.window!==task.window||r.scenario!==task.scenario)||
     new Set(matches.map(m=>m.id)).size!==160||new Set(matches.map(m=>m.issue.inputs)).size!==160)invalid();
  for(const [i,f] of formations.entries()){
    if(f.first!==(r.window==="rolling"?1+i*20:1)||f.last!==160+i*20||f.through!==matches[i*20].issue.issued||
      (f.garch===null)!==(f.garch_failure!==null)||f.fits.some((x,j)=>x.model!==regression[j]||x.samples>=f.last-f.first+1))invalid();
  }
  for(const [i,row] of matches.entries()){
    const p=row.issue,o=p.observation;
    const late=r.scenario==="late"&&i%8===0;
    if(p.protocol!==protocol||p.source!==source||p.formation!==matches[i-i%20].issue.formation||
      row.split!==(i<80?"validation":"reserved")||o.number!==160+i||o.end!==p.issued||
      Date.parse(p.issued)!==day(o.number)||Date.parse(p.due)!==day(o.number+1)||
      (i<159&&row.realized!==matches[i+1].issue.observation.rv)||row.overnight>row.realized||
      o.overnight>o.rv||o.missing.join()!==(late?"SIM-01":"")||o.coverage!==(late ? .9 : 1)||
      [o.rho,o.spread,o.divergence,o.bracket_rho,o.bracket_spread,o.bracket_divergence].some(x=>(x===null)!==late)||
      row.common!==p.estimates.every(e=>!e.reason)||p.estimates.some((e,j)=>{
        const l=row.losses[j];
        return e.model!==models[j]||l.model!==e.model||(l.error===null)!==(e.reason!==null)||
          (l.qlike===null)!==(e.reason!==null)||(late&&j>=8&&e.reason===null);
      }))invalid();
  }
  for(const [i,group] of summary.entries()){
    const rows=matches.slice(i*80,i*80+80),common=rows.filter(r=>r.common);
    if(group.split!==(i?"reserved":"validation")||group.common!==common.length||
      group.high!==common.filter(m=>m.issue.observation.high).length)invalid();
    for(const [j,s] of group.scores.entries()){
      const ref=j>=8?6:2;
      const eligible=rows.filter(m=>m.losses[j].qlike!==null);
      const pairs=eligible.filter(m=>m.losses[ref].qlike!==null);
      if(s.model!==models[j]||s.reference!==models[ref]||s.eligible!==eligible.length||s.common!==group.common||
        s.paired.count!==pairs.length||(s.available_qlike===null)!==!s.eligible||
        [s.qlike,s.bias,s.mae].some(x=>(x===null)!==!s.common)||
        (!s.paired.reason&&pairs.some((p,k)=>k>0&&pairs[k-1].issue.due!==p.issue.issued))||
        (s.common>0&&Math.abs(common.reduce((a,m)=>a+m.losses[j].qlike!,0)/s.common-s.qlike!)>1e-8))invalid();
    }
  }
  return saved;
}

export async function fetchVariance(target:Settings|string,signal:AbortSignal){
  const response=typeof target==="string"?await fetch(base+"/"+hash.parse(target),{signal,cache:"no-store"}):
    await fetch(base,{method:"POST",body:JSON.stringify(request.parse(target)),headers:{"Content-Type":"application/json"},
      signal,cache:"no-store"});
  if(response.status===404)throw Error("Study unavailable in this local profile.");
  if(!response.ok)throw Error("Check local storage and the variance model version.");
  return parseVariance(await response.json(),target);
}
