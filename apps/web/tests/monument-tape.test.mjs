import assert from "node:assert/strict";
import { test } from "node:test";
import { bookmark, chartLink, parseFrame, tapeExport } from "../lib/monument-tape.ts";

const id="a".repeat(64), cursor={id,minute:1}, name="FAKE-CE", put="FAKE-PE";
const start="2026-12-01T05:05:00Z", expiry="2026-12-08T10:00:00Z";
const anchor={id:"b".repeat(64),chain:{
  analysis_ready:true,cutoff:"2026-12-01T05:00:00Z",future_expiry:expiry,spot:{value:25000},
  rate:0.06,dividend:0.01,basis:12,vix:{value:16},legs:["CE","PE"].map(side=>({
    instrument:{side,strike:25000,expiry,contract:"FAKE-"+side},
  })),
}};
function example(){
  const candle=()=>({first:5,last:6,low:4,high:7,twap:5.5,ema20:null,
    last_event:"2026-12-01T05:05:45Z",received:"2026-12-01T05:05:45.120000Z"});
  const cutoff="2026-12-01T05:06:00Z";
  return {id,minute:1,cutoff,classification:"synthetic-model",execution:"disabled",source:"f".repeat(64),
    request:{anchor:anchor.id,contract:name,latency:"regular"},
    model:{start,expiry,future_expiry:expiry,strike:25000,call:name,put,selected:"CE",spot:25000,basis:12,
      spot_vol:0.16,option_vol:0.17,rate:0.06,dividend:0.01,seed:"c".repeat(64),latency:"regular"},
    minutes:[{start,end:cutoff,spot:candle(),future:candle(),CE:candle(),PE:candle()}],five:[]};
}

test("chart URLs round trip and close without modifying the snapshot or unrelated parameters",()=>{
  const url=new URL("http://localhost/monument?snapshot="+anchor.id+"&theme=black#chain"), original=url.href;
  const view={name,cursor,focus:1,width:5,zoom:15,side:"PE",underlying:"future"};
  assert.deepEqual(bookmark(chartLink(url,view)),view);
  for(const minute of ["","-1","0","2.5","61","x"]){
    url.searchParams.set("minute",minute);
    assert.equal(bookmark(url),undefined);
  }
  assert.equal(chartLink(url).href,original);
  assert.throws(()=>tapeExport("../orders"));
});

test("chart frame must refer to the chosen synthetic snapshot, pair and requested minute",()=>{
  const f=example();
  assert.deepEqual(parseFrame(f,anchor,name,cursor),f);
  for(const change of [
    x=>{x.model.put=name;},x=>{x.model.rate=0.05;},x=>{x.execution="enabled";},
    x=>{x.request.anchor=id;},x=>{x.id=anchor.id;},x=>{x.model.selected="PE";},
    x=>{x.model.start=anchor.chain.cutoff;},x=>{x.minute=2;},x=>{x.model.latency="delayed";},
    x=>{x.cutoff=expiry;},x=>{x.raw=[];},
  ]){
    const data=example();
    change(data);
    assert.throws(()=>parseFrame(data,anchor,name,cursor));
  }
  assert.throws(()=>parseFrame(f,anchor,name,"regular"));
  assert.throws(()=>parseFrame(f,anchor,put,cursor));
});

test("reject future aggregates, mismatched clocks, invented gaps and unseasoned averages",()=>{
  for(const change of [
    x=>x.five.push(x.minutes[0]),x=>x.minutes.push(x.minutes[0]),
    x=>{x.minutes[0].spot.high=5;},x=>{x.minutes[0].CE=null;},
    x=>{x.minutes[0].future.ema20=1;},x=>{x.minutes[0].PE.twap=null;},
    x=>{x.minutes[0].CE.received=expiry;},x=>{x.minutes[0].PE.received=start;},
    x=>{x.minutes[0].end=expiry;},x=>{x.minutes[0].spot.last_event=start;},
  ]){
    const f=example();
    change(f);
    assert.throws(()=>parseFrame(f,anchor,name,cursor));
  }
});
