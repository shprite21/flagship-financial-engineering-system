import { z } from "zod";
import type { Snapshot } from "./monument";

const hash = z.string().regex(/^[a-f0-9]{64}$/);
const time = z.string().datetime();
const num = z.number().finite();
const positive = num.positive();
const pair = z.tuple([num,num]).refine(([lo,hi])=>lo<0 && hi>0);
const issue = z.enum(["bound","convexity","vertical","parity","nonmonotone_delta"]);
const node = z.object({
  contract:z.string().regex(/^[A-Z0-9._:-]{1,72}$/), side:z.enum(["CE","PE"]), strike:positive, k:num,
  bid:positive, mid:positive, ask:positive, size_lots:num.min(1), bid_iv:positive, mid_iv:positive, ask_iv:positive,
  holdout:z.boolean(), weight:num.min(0).max(1), fitted_iv:positive, fitted_price:positive,
  residual:num, atm_sensitivity:num, parity_low:num, parity_high:num, parity_target:num,
  violations:z.array(issue),
}).strict().refine(n=>n.bid<n.mid && n.mid<n.ask && n.bid_iv<n.mid_iv && n.mid_iv<n.ask_iv &&
  n.holdout===(n.weight===0) && (!n.holdout || n.atm_sensitivity===0) && n.parity_low<=n.parity_high &&
  Math.abs(n.fitted_price-n.mid-n.residual)<1e-8);
const fit = z.object({
  snapshot:hash, cycle:z.enum(["weekly","monthly"]), expiry:time, years:positive, forward:positive, discount:positive,
  domain:pair, coefficients:z.tuple([positive,num,num]), condition:positive.max(1e8), objective:num.min(0),
  test_rmse:num.min(0), bid_stress:positive, ask_stress:positive, nodes:z.array(node).length(42),
}).strict();
const slice = z.object({
  expiry:time, years:positive, forward:positive, share:num.min(0).max(1), domain:pair,
  iv:z.array(positive.nullable()).length(51), atm:positive, move_points:positive, call25:positive.nullable(),
  put25:positive.nullable(), reversal:num.nullable(), butterfly:num.nullable(), violations:z.array(issue),
}).strict().refine(s=>(s.call25===null || s.put25===null)===(s.reversal===null) &&
  (s.reversal===null)===(s.butterfly===null));
const study = z.object({
  id:hash, anchor:hash, classification:z.literal("synthetic-fit"), execution:z.literal("disabled"),
  schema_version:z.literal(1), source:hash, report:z.object({
    cutoff:time, spot:positive, rate:num, dividend:num, fits:z.tuple([fit,fit]),
    grid:z.array(num).length(51), slices:z.array(slice).length(9), min_calendar_change:num, min_calendar_k:num,
    flags:z.array(z.string().regex(/^(calendar|(quote|fit)_(bound|convexity|vertical|parity|nonmonotone_delta))$/)),
  }).strict(),
}).strict();
export type Study = z.infer<typeof study>;
export type SurfaceReport = Study["report"];

export function parseStudy(data:unknown, anchor:Snapshot):Study {
  const result=study.parse(data);
  const r=result.report, c=anchor.chain;
  const fail=()=>{throw new Error("Study does not match the selected snapshot.");};
  if(result.anchor!==anchor.id || !c.analysis_ready || c.cutoff!==r.cutoff || c.spot.value!==r.spot ||
    c.rate!==r.rate || c.dividend!==r.dividend || r.fits[0].cycle!=="weekly" || r.fits[1].cycle!=="monthly" ||
    r.fits[0].snapshot===r.fits[1].snapshot || r.grid.some((k,i)=>k!==(i-25)/1000))fail();
  const ids=new Set<string>();
  const flags=new Set<string>();
  const [near,far]=r.fits;
  const left=Math.max(near.domain[0],far.domain[0]), right=Math.min(near.domain[1],far.domain[1]);
  if(r.min_calendar_k<left || r.min_calendar_k>right)fail();
  if(r.min_calendar_change < -1e-12)flags.add("calendar");
  r.fits.forEach((fit,which)=>{
    const sl=r.slices[which*8], active=fit.cycle===c.cycle;
    if(fit.expiry!==sl.expiry || fit.years!==sl.years || fit.forward!==sl.forward ||
      fit.domain[0]!==fit.nodes[0].k || fit.domain[1]!==fit.nodes.at(-1)?.k ||
      fit.domain.some((v,i)=>v!==sl.domain[i]) || (active && (fit.snapshot!==anchor.id || fit.expiry!==c.expiry)) ||
      Math.abs(fit.nodes.reduce((sum,n)=>sum+n.weight,0)-1)>1e-9)fail();
    fit.nodes.forEach((n,i)=>{
      const leg=c.legs[i];
      if(!leg || ids.has(n.contract) || n.side!==leg.instrument.side || n.strike!==leg.instrument.strike ||
        n.holdout!==(Math.floor(i/2)%4===2) || (i%2===1 && n.k!==fit.nodes[i-1].k) ||
        (i>=2 && n.k<=fit.nodes[i-2].k) ||
        (active && (n.contract!==leg.instrument.contract || n.mid!==leg.mid || n.bid!==leg.quote?.bid ||
          n.ask!==leg.quote?.ask || n.mid_iv!==leg.mid_fit?.iv || n.bid_iv!==leg.bid_fit?.iv ||
          n.ask_iv!==leg.ask_fit?.iv)))fail();
      ids.add(n.contract);
      for(const v of n.violations)flags.add("quote_"+v);
    });
  });
  r.slices.forEach((s,i)=>{
    const start=Date.parse(near.expiry), end=Date.parse(far.expiry);
    if(s.share!==i/8 || Date.parse(s.expiry)<=Date.parse(r.cutoff) ||
      Date.parse(s.expiry)!==start+(end-start)*s.share ||
      Math.abs((Date.parse(s.expiry)-Date.parse(r.cutoff))/31536000000-s.years)>1e-12 ||
      (i>0 && i<8 && (s.domain[0]!==left || s.domain[1]!==right)) ||
      (i && Date.parse(s.expiry)<=Date.parse(r.slices[i-1].expiry)) || s.atm!==s.iv[25] ||
      s.iv.some((iv,j)=>(iv===null)!==(r.grid[j]<s.domain[0] || r.grid[j]>s.domain[1])))fail();
    for(const v of s.violations)flags.add("fit_"+v);
  });
  if([...flags].sort().join(",")!==r.flags.join(","))fail();
  return result;
}

const base="/integrations/engine/api/research/monument/surfaces";
export const surfaceExport=(id:string)=>base+"/"+hash.parse(id)+"/export";
export async function loadStudy(anchor:Snapshot,signal:AbortSignal) {
  const response=await fetch(base,{method:"POST",signal,cache:"no-store",
    headers:{"Content-Type":"application/json"},body:JSON.stringify({anchor:hash.parse(anchor.id)})});
  if(response.status===404)throw new Error("Snapshot missing from this profile. Reopen the fixture.");
  if(!response.ok)throw new Error("Check the calculation version and local engine.");
  return parseStudy(await response.json(),anchor);
}
