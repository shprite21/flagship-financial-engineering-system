import { z } from "zod";
import type { Snapshot } from "./monument";

const hash = z.string().regex(/^[0-9a-f]{64}$/);
const time = z.string().datetime();
const positive = z.number().finite().positive();
const latency = z.enum(["regular", "delayed"]);
const contract = z.string().regex(/^[A-Z0-9._:-]{1,72}$/);
const candle = z.object({
  first:positive, high:positive, low:positive, last:positive, last_event:time, received:time,
  ema20:positive.nullable(), twap:positive.nullable(),
}).strict().refine(c => c.low <= Math.min(c.first,c.last) && c.high >= Math.max(c.first,c.last) &&
  Date.parse(c.last_event) <= Date.parse(c.received)).nullable();
const bar = z.object({ start:time, end:time, spot:candle, future:candle, CE:candle, PE:candle }).strict();
const model = z.object({
  start:time, expiry:time, future_expiry:time, strike:positive, call:contract, put:contract,
  selected:z.enum(["CE","PE"]), spot:positive, basis:z.number().finite(), spot_vol:positive,
  option_vol:positive, rate:z.number().finite(), dividend:z.number().finite(), seed:hash, latency,
}).strict();
const request = z.object({ anchor:hash, contract, latency }).strict();
const response = z.object({
  id:hash, classification:z.literal("synthetic-model"), execution:z.literal("disabled"), source:hash,
  request, model, minute:z.number().int().min(1).max(60), cutoff:time,
  minutes:z.array(bar).min(1).max(60), five:z.array(bar).max(12),
}).strict();
export type Frame = z.infer<typeof response>;
export type Bar = z.infer<typeof bar>;
export type Stream = "spot" | "future" | "CE" | "PE";
export type Latency = z.infer<typeof latency>;
export type Cursor = { id:string; minute:number };
export type View = {
  cursor?:Cursor; focus?:number; name:string; width:1|5; zoom:15|30|60; underlying:"spot"|"future"; side:"CE"|"PE";
};

export function bookmark(url:URL):View | undefined {
  const q = url.searchParams, id = q.get("tape"), name = q.get("leg"), minute = Number(q.get("minute"));
  if (!id || !hash.safeParse(id).success || !name || !contract.safeParse(name).success ||
      !Number.isInteger(minute) || minute < 1 || minute > 60) return;
  const focus=Number(q.get("inspect"));
  return { cursor:{id,minute}, ...(Number.isInteger(focus) && focus>=1 && focus<=minute?{focus}:{}),
    name, width:q.get("bar")==="5"?5:1,
    zoom:q.get("zoom")==="15"?15:q.get("zoom")==="60"?60:30,
    underlying:q.get("ref")==="future"?"future":"spot", side:q.get("side")==="PE"?"PE":"CE" };
}

const studies=["forecast","momentum","decision"] as const;
export function chartStudy(url:URL,cursor?:Cursor) {
  if(!cursor)return;
  return studies.find(key=>url.searchParams.has(key)&&(key!=="decision"||cursor.minute<=44));
}

export function chartLink(url:URL, view?:View) {
  const q=url.searchParams;
  const active=chartStudy(url,view?.cursor);
  for(const key of studies)if(key!==active)q.delete(key);
  if(active!=="forecast")q.delete("attribution");
  for (const key of ["tape","leg","minute","bar","zoom","ref","side","inspect"]) q.delete(key);
  if (view?.cursor) {
    if(view.focus)q.set("inspect",String(view.focus));
    q.set("tape",view.cursor.id); q.set("leg",view.name); q.set("minute",String(view.cursor.minute));
    q.set("bar",String(view.width)); q.set("zoom",String(view.zoom));
    q.set("ref",view.underlying); q.set("side",view.side);
  }
  return url;
}

export function parseFrame(raw:unknown, anchor: Snapshot, name:string, requested:Cursor|Latency):Frame {
  const f=response.parse(raw), m=f.model, start=Date.parse(m.start);
  const chosen=anchor.chain.legs.find(l=>l.instrument.contract===name)?.instrument;
  const invalid=()=>{throw new Error("Chart does not match the selected contract and replay time.");};
  if (!anchor.chain.analysis_ready || !chosen || f.request.contract!==name || f.request.anchor!==anchor.id ||
      f.request.latency!==m.latency || chosen.strike!==m.strike || chosen.side!==m.selected ||
      chosen.expiry!==m.expiry || m.future_expiry!==anchor.chain.future_expiry ||
      m.spot!==anchor.chain.spot.value || m.basis!==anchor.chain.basis ||
      !(["CE","PE"] as const).every(side=>anchor.chain.legs.some(l=>l.instrument.strike===m.strike &&
        l.instrument.side===side && l.instrument.contract===(side==="CE"?m.call:m.put))) ||
      start !== (Math.floor(Date.parse(anchor.chain.cutoff)/300000)+1)*300000 ||
      m.rate!==anchor.chain.rate || m.dividend!==anchor.chain.dividend ||
      m.spot_vol!==anchor.chain.vix.value/100 ||
      start+3600000>=Math.min(Date.parse(m.expiry), Date.parse(m.future_expiry)) ||
      Date.parse(f.cutoff)!==start+60000*f.minute ||
      (typeof requested==="string" ? requested!==m.latency || f.minute!==30 :
        requested.id!==f.id || requested.minute!==f.minute)) invalid();
  for (const width of [1,5]) {
    const rows=width===1?f.minutes:f.five;
    if(rows.length!==Math.floor(f.minute/width)) invalid();
    rows.forEach((row,i)=>{
      const end=start+(i+1)*width*60000;
      if(Date.parse(row.start)!==end-width*60000 || Date.parse(row.end)!==end)invalid();
      for(const stream of ["spot","future","CE","PE"] as const){
        const c=row[stream];
        const gap=m.latency==="delayed" && m.selected===stream ? Math.floor(16/width) : -1;
        if((c===null)!==(i===gap))invalid();
        if(c && (Date.parse(c.last_event)!==end-15000 || Date.parse(c.received)>end ||
          (c.twap===null)!==(gap>=0 && i>gap) ||
          (c.ema20===null)!==(i-(gap>=0 && i>gap?gap:-1)<20)))invalid();
      }
    });
  }
  return f;
}

const base="/integrations/engine/api/research/monument/tapes";
export const tapeExport=(id:string)=>base+"/"+hash.parse(id)+"/export";

export async function fetchFrame(anchor:Snapshot, name:string, target:Cursor|Latency, signal:AbortSignal) {
  const res=typeof target==="string" ?
    await fetch(base,{method:"POST",headers:{"Content-Type":"application/json"},cache:"no-store",signal,
      body:JSON.stringify(request.parse({anchor:anchor.id,contract:name,latency:target}))}) :
    await fetch(base+"/"+hash.parse(target.id)+"/frames/"+target.minute,{cache:"no-store",signal});
  if(res.status===404)throw new Error("This replay is missing from the local profile.");
  if(!res.ok)throw new Error("Cannot open this replay. Check the source version and local engine.");
  return parseFrame(await res.json(),anchor,name,target);
}
