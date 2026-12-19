import {z} from "zod";
import {instrumentSchema, type Snapshot} from "./monument";
import {forecast, observation} from "./monument-forecast";
import type {Frame} from "./monument-tape";

const base="/integrations/engine/api/research/monument/decisions";
const hash=z.string().regex(/^[0-9a-f]{64}$/);
const side=z.enum(["CE","PE"]);
const choice=z.enum(["CE","PE","ABSTAIN"]);
const minute=z.number().int().min(1).max(44);
const instant=z.string().datetime();
const count=z.number().int().nonnegative();
const amount=z.number().finite().nullable();
const quote=z.object({
  symbol:z.string(),instrument_version:hash,sequence:count,event:instant,received:instant,
  bid:z.number().positive(),ask:z.number().positive(),bid_size:count,ask_size:count,
  last:z.null(),traded:z.null(),volume:z.null(),oi:z.null(),prior_oi:z.null(),provider_iv:z.null(),
}).strict().refine(q=>q.ask>q.bid);
const terms=z.object({
  instrument:instrumentSchema,iv:z.number().positive().max(10),anchor_half_ticks:count.positive(),
  bid_size:count,ask_size:count,
}).strict();
const candidate=z.object({
  side,quote:quote.nullable(),reasons:z.array(z.string().min(1).max(80)).max(20),
  scenario_pnl_inr:z.array(z.number().finite()).max(6),mean_inr:amount,worst_inr:amount,
}).strict();
const outcome=z.object({
  side,status:z.enum(["blocked_at_issue","no_entry","unpriced_exit","matured"]),
  entry:quote.nullable(),exit:quote.nullable(),midpoint_pnl_inr:amount,net_inr:amount,
  stressed_inr:amount,conservative_floor_inr:amount,
}).strict();
const issue=z.object({
  classification:z.literal("synthetic-quote-replay"),execution:z.literal("disabled"),signal:z.literal("NO SIGNAL"),
  source:hash,cutoff:instant,horizon:instant,minute,closes:z.array(observation).min(1).max(44),prediction:forecast,
  terms:z.object({legs:z.tuple([terms,terms]),rate:z.number().finite(),dividend:z.number().finite()}).strict(),
  legs:z.tuple([candidate,candidate]),illustrative_choice:choice,spot_only:choice,
  fee_paise_per_side:z.literal(2000),stress_ticks_per_side:z.literal(1),
}).strict();
const receipts=z.array(quote).max(4);
const record=z.object({id:hash,issue,review:z.object({
  issue_id:hash,issue,through:instant,receipts:z.tuple([receipts,receipts]),outcomes:z.tuple([outcome,outcome]),
  selected_net_inr:amount,spot_only_net_inr:amount,no_trade_net_inr:z.literal(0),
}).strict().nullable()}).strict();
export type Decision=z.infer<typeof record>;
export type Receipt=z.infer<typeof quote>;
type Task={id:string}|{frozen:Decision}|null;
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
function check(valid:unknown):asserts valid{
  if(!valid)throw Error("Decision evidence differs from the chart.");
}

export function parseDecision(raw:unknown,frame:Frame,anchor:Snapshot,task:Task){
  const value=record.parse(raw);
  const {issue:i,review:r}=value, p=i.prediction, m=frame.model;
  if(task===null)check(r===null);
  else if("id" in task)check(task.id===value.id);
  else check(!task.frozen.review&&r?.issue_id===task.frozen.id&&same(i,task.frozen.issue));
  check(anchor.id===frame.request.anchor&&i.minute===frame.minute&&i.closes.length===frame.minute&&
    i.cutoff===frame.cutoff&&Date.parse(i.horizon)===Date.parse(i.cutoff)+900000&&
    i.terms.rate===m.rate&&i.terms.dividend===m.dividend&&p.origin===frame.minute&&
    p.issued===i.cutoff&&p.due===i.horizon&&p.horizon===15&&p.available===Math.min(i.minute,21)&&
    (p.reason==="warmup")===(i.minute<21));
  i.closes.forEach((c,j)=>{
    const bar=frame.minutes[j], spot=bar.spot;
    check(spot&&c.end===bar.end&&c.event===spot.last_event&&c.received===spot.received&&c.spot===spot.last);
  });
  if(r)check(value.id!==r.issue_id&&same(i,r.issue)&&Date.parse(r.through)===Date.parse(i.horizon)+30250);
  i.legs.forEach((leg,j)=>{
    const term=i.terms.legs[j], inst=term.instrument, name=j===0?m.call:m.put;
    const line=anchor.chain.legs.find(l=>l.instrument.contract===name), book=line?.quote;
    check(line&&book&&book.ask!==null&&book.bid!==null&&same(instrumentSchema.parse(line.instrument),inst)&&
      inst.side===(j===0?"CE":"PE")&&inst.side===leg.side&&inst.expiry===m.expiry&&inst.strike===m.strike&&
      line.mid_fit?.iv===term.iv&&book.ask_size===term.ask_size&&book.bid_size===term.bid_size&&
      term.anchor_half_ticks===Math.max(1,Math.ceil((book.ask-book.bid)/(2*inst.tick)-1e-8)));
    const bar=frame.minutes[i.minute-1], mark=bar[leg.side], q=leg.quote;
    const validQuote=(x:Receipt,index:number)=>x.symbol===inst.symbol&&x.instrument_version===book.instrument_version&&
      x.sequence===index*2+j&&x.ask_size===term.ask_size&&x.bid_size===term.bid_size&&
      Date.parse(x.event)===Date.parse(m.start)+index*15000&&Date.parse(x.received)===Date.parse(x.event)+120&&
      [x.bid,x.ask].every(n=>Math.abs(n/inst.tick-Math.round(n/inst.tick))<1e-8);
    check(mark?q&&q.event===mark.last_event&&q.received===mark.received&&validQuote(q,i.minute*4-1):
      !q&&leg.reasons.includes("missing_quote"));
    if(p.reason)check(leg.reasons.includes(p.reason));
    const blocked=leg.reasons.length>0;
    check(leg.scenario_pnl_inr.length===(blocked?0:6)&&(leg.mean_inr===null)===blocked&&
      (leg.worst_inr===null)===blocked);
    if(blocked)check(i.illustrative_choice!==leg.side&&i.spot_only!==leg.side);
    if(!r)return;
    // In the current simulator both windows include samples at +15s and +30s.
    // Its single late event (+45s) is outside these windows. Never accept a later fill.
    const rows=r.receipts[j], row=r.outcomes[j];
    check(row.side===leg.side&&rows.length===4&&rows.every((x,k)=>
      validQuote(x,i.minute*4+[1,2,61,62][k])));
    const eligible=(x:Receipt)=>Math.min(x.bid_size,x.ask_size)>=inst.lot;
    const entry=blocked?null:rows.slice(0,2).find(eligible)??null;
    const exit=entry?rows.slice(2).find(eligible)??null:null;
    check(same(entry,row.entry)&&same(exit,row.exit)&&
      row.status===(blocked?"blocked_at_issue":!entry?"no_entry":!exit?"unpriced_exit":"matured")&&
      [row.midpoint_pnl_inr,row.net_inr,row.stressed_inr].every(n=>(n!==null)===!!exit)&&
      (row.conservative_floor_inr!==null)===(!!entry&&!exit));
  });
  if(r){
    function net(c:typeof i.spot_only){
      const row=r?.outcomes.find(x=>x.side===c);
      return !row||row.status==="no_entry"?0:row.net_inr;
    }
    check(r.selected_net_inr===net(i.illustrative_choice)&&r.spot_only_net_inr===net(i.spot_only));
  }
  return value;
}

export const decisionExport=(id:string)=>base+"/"+hash.parse(id)+"/export";
export async function fetchDecision(frame:Frame,anchor:Snapshot,task:Task,signal:AbortSignal){
  const tape=hash.parse(frame.id);
  minute.parse(frame.minute);
  const reveal=task!==null&&"frozen" in task;
  const id=task===null?"":hash.parse(reveal?task.frozen.id:task.id);
  const url=base+(id?"/"+id:"")+(reveal?"/reviews":"");
  const body=reveal?{tape}:id?undefined:{tape,minute:frame.minute};
  const response=await fetch(url,{signal,cache:"no-store",...(body?
    {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{})});
  if(!response.ok)throw Error("Decision replay unavailable in this profile.");
  return parseDecision(await response.json(),frame,anchor,task);
}
