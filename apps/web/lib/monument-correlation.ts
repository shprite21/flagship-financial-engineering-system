import { z } from "zod";
import type { Snapshot } from "./monument";

const id=z.string().regex(/^[a-f0-9]{64}$/), symbol=z.string().regex(/^[A-Z0-9._:-]{1,72}$/);
const utc=z.string().datetime(), n=z.number().finite(), opt=n.nullable(), unit=n.min(0).max(1);
const count=n.int().nonnegative(), vol=n.positive();
const iv=z.tuple([vol,vol,vol]).refine(([b,m,a])=>b<=m&&m<=a).nullable();
const flags=z.array(z.enum(["incomplete","small_denominator","outside_range","non_psd_uniform","impossible_variance"]));
const term=z.object({
  expiry:utc,interpolated:z.boolean(),coverage:unit,observed:count.max(50),
  excluded:z.array(z.object({name:symbol,reason:z.enum(["missing","clock","stale","liquidity","bounds","forward","calendar"])}).strict()),
  age_min_ms:n.nonnegative(),age_max_ms:n.nonnegative(),index_iv:iv,stock_ivs:z.array(iv).length(50),
  flags,weighted_iv:opt,diagonal:opt,cross:opt,denominator:opt,raw:opt,implied:opt,matched_realized:opt,
  spread:opt,bid_scenario:opt,ask_scenario:opt,equal_weight:opt,bid_flags:flags,ask_flags:flags,equal_flags:flags,
  sectors:z.array(z.object({name:symbol,weight:unit,average_iv:vol,dispersion:n.nonnegative()}).strict()),
}).strict();
const risk=z.object({
  missing:z.array(symbol),coverage:unit,reason:z.enum(["incomplete","zero_variance","non_psd","small_denominator"]).nullable(),
  rank:count.max(50).nullable(),min_eigenvalue:opt,direct_sample_variance:opt,variance:opt,diagonal:opt,
  cross:opt,average:opt,stock_sigma:z.array(vol),return_dispersion:opt,volatility_dispersion:opt,
  sectors:z.array(z.object({name:symbol,return_dispersion:n.nonnegative(),volatility_dispersion:n.nonnegative()}).strict()),
}).strict();
const grid=z.array(z.array(n).length(50)).length(50);
const frame=z.object({start:utc,end:utc,inputs:id,risk,terms:z.tuple([term,term,term]),
  matrix:z.object({correlation:grid,covariance:grid}).strict().nullable()}).strict();
const simulation=z.object({names:count.min(1).max(200),volatility_pct:count.max(100),
  rho_bp:n.int().min(-10000).max(10000).nullable()}).strict()
  .refine(s=>s.rho_bp===null||(s.names>1&&s.rho_bp*(s.names-1)>=-10000));
const request=z.object({anchor:id,shape:z.enum(["broad","concentrated"]),
  stress:z.enum(["base","high_index","stale","late"]),shrink:z.boolean(),simulation}).strict();
const view=z.object({id,body:z.object({
  version:z.literal(1),classification:z.literal("synthetic-atm-proxy"),execution:z.literal("disabled"),
  signal:z.literal("NO SIGNAL"),source:id,request,frames:z.array(frame).length(6),
  assets:z.array(z.object({symbol,sector:symbol,weight:unit.positive()}).strict()).length(50),
  curve:z.object({lower:opt,rho:opt,sigma:n.nonnegative(),sensitivity:z.array(z.tuple([n,n.nonnegative()]))}).strict(),
}).strict()}).strict();

export type Settings=z.infer<typeof request>;
export type Study=z.infer<typeof view>["body"];
export type Correlation=z.infer<typeof view>;
export type Frame=z.infer<typeof frame>;
export type Term=z.infer<typeof term>;
export const defaultStudy=(anchor:string):Settings=>({anchor,shape:"broad",stress:"base",shrink:false,
  simulation:{names:50,volatility_pct:25,rho_bp:4000}});
const base="/integrations/engine/api/research/monument/correlation";
export const correlationExport=(key:string)=>base+"/"+id.parse(key)+"/export";
const near=(a:number,b:number)=>Math.abs(a-b)<1e-10;
function reject():never{throw new Error("Correlation study does not match the selected inputs.");}

export function parseCorrelation(raw:unknown,anchor:Snapshot,target:Settings|string){
  const result=view.parse(raw);
  const {assets,frames,request:r,curve}=result.body;
  const {names,rho_bp:rho}=r.simulation;
  if(!anchor.chain.analysis_ready||anchor.id!==r.anchor||
    (typeof target==="string"?result.id!==target:JSON.stringify(request.parse(target))!==JSON.stringify(r))||
    assets.some((a,i)=>a.symbol!=="SIM-"+String(i+1).padStart(2,"0"))||new Set(assets.map(a=>a.sector)).size!==5||
    !near(assets.reduce((s,a)=>s+a.weight,0),1)||curve.sensitivity.length!==(names===1?0:101)||
    (names===1?(curve.lower!==null||curve.rho!==null):
      curve.lower===null||curve.rho===null||!near(curve.lower,-1/(names-1))||
      !near(curve.rho,rho===null?curve.lower:rho/10000)))reject();
  const sectors=new Set(assets.map(a=>a.sector));
  const groupsOk=(rows:{name:string}[])=>new Set(rows.map(v=>v.name)).size===5&&rows.every(v=>sectors.has(v.name));
  if(curve.sensitivity.some(([x,y],i,points)=>x<curve.lower!-1e-12||x>1+1e-12||
      (i>0&&(x<=points[i-1][0]||y<points[i-1][1]))))reject();
  const end=Date.parse(anchor.chain.cutoff);
  for(const [i,f] of frames.entries()){
    const {matrix,risk:v,terms}=f;
    const late=i===5&&r.stress==="late",gap=late||(i===5&&r.stress==="stale");
    const impossible=i===5&&r.stress==="high_index";
    if(Date.parse(f.end)!==end-(5-i)*60000||Date.parse(f.start)!==Date.parse(f.end)-1200000||
      (matrix===null)!==late||v.reason!==(late?"incomplete":null)||
      !near(v.coverage,late?1-assets[0].weight:1)||v.stock_sigma.length!==(late?0:50)||
      v.missing.join()!==(late?assets[0].symbol:"")||v.sectors.length!==(late?0:5)||(!late&&!groupsOk(v.sectors))||
      terms[0].expiry!==frames[0].terms[0].expiry||terms[2].expiry!==frames[0].terms[2].expiry||
      terms[anchor.chain.cycle==="weekly"?0:2].expiry!==anchor.chain.expiry||
      Date.parse(terms[1].expiry)!==Date.parse(f.end)+12*86400000||
      !(f.end<terms[0].expiry&&terms[0].expiry<terms[1].expiry&&terms[1].expiry<terms[2].expiry))reject();
    if([v.variance,v.direct_sample_variance,v.average,v.diagonal,v.cross,v.rank,v.min_eigenvalue,
      v.return_dispersion,v.volatility_dispersion].some(x=>(x===null)!==late))reject();
    if(matrix)for(let j=0;j<50;j++){
      if(!near(matrix.correlation[j][j],1)||matrix.covariance[j][j]<=0)reject();
      for(let k=0;k<j;k++)if(Math.abs(matrix.correlation[j][k])>1+1e-10||
        !near(matrix.correlation[j][k],matrix.correlation[k][j])||
        !near(matrix.covariance[j][k],matrix.covariance[k][j]))reject();
    }
    for(const [j,t] of terms.entries()){
      if(t.interpolated!==(j===1)||!t.index_iv||t.age_min_ms>t.age_max_ms||
        t.observed!==(gap?49:50)||!near(t.coverage,gap?1-assets[0].weight:1)||
        t.stock_ivs.some((x,k)=>(x===null)!==(gap&&k===0))||
        t.excluded.length!==(gap?1:0)||t.sectors.length!==(gap?0:5)||(!gap&&!groupsOk(t.sectors))||
        (gap&&(t.excluded[0].name!==assets[0].symbol||t.excluded[0].reason!==(late?"missing":"stale")))||
        t.flags.includes("incomplete")!==gap||t.flags.includes("impossible_variance")!==impossible||
        (t.flags.length>0)!==(gap||impossible)||
        [t.raw,t.matched_realized,t.weighted_iv,t.cross,t.diagonal,t.denominator,t.bid_scenario,
          t.ask_scenario,t.equal_weight].some(x=>(x===null)!==gap)||
        (gap||impossible?(t.implied!==null||t.spread!==null):
          t.implied===null||t.implied!==t.raw||Math.abs(t.implied)>1||t.spread===null||
          !near(t.spread,t.implied-t.matched_realized!)))reject();
    }
  }
  return result;
}

export async function fetchCorrelation(anchor:Snapshot,target:Settings|string,signal:AbortSignal){
  const response=typeof target==="string"?await fetch(base+"/"+id.parse(target),{signal,cache:"no-store"}):
    await fetch(base,{method:"POST",body:JSON.stringify(request.parse(target)),cache:"no-store",
      headers:{"Content-Type":"application/json"},signal});
  if(response.status===404)throw new Error("This study is missing from the local profile.");
  if(!response.ok)throw new Error("Check the saved chain and local engine version.");
  return parseCorrelation(await response.json(),anchor,target);
}
