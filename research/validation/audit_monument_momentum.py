"""Reconstruct simulated price, lot and option measures without importing the engine."""
import argparse
from datetime import timedelta
import json
from math import exp, log, pi, sqrt
from pathlib import Path

import numpy as np
from scipy.special import ndtr
from scipy.stats import skew, kurtosis

from audit_monument_variance import Checks, digest, require, stamp

MINUTE=timedelta(minutes=1)
STEP=timedelta(seconds=15)
YEAR=365*86400


def strength(c,series,ref,out):
    p=np.array([v["last"] for v in series])
    high=np.array([v["high"] for v in series])
    low=np.array([v["low"] for v in series])
    n=len(p)
    prev=np.r_[ref["close"],p[:-1]]
    tr=np.maximum(high,prev)-np.minimum(low,prev)
    c(out["tr"],tr[-1])
    c(out["atr14"],np.mean(tr[-14:]) if n>=14 else None)
    c(out["day_low"],low.min())
    c(out["day_high"],high.max())
    c(out["opening_low"],low[:15].min() if n>=15 else None)
    c(out["opening_high"],high[:15].max() if n>=15 else None)
    c(out["intraday"],p[-1]/series[0]["first"]-1)
    c(out["opening_gap"],series[0]["first"]/ref["close"]-1)
    c(out["twap_gap"],p[-1]/series[-1]["twap"]-1)
    ema=None
    if n>=20:
        ema=p[:20].mean()
        for v in p[20:]:
            ema+=(v-ema)*2/21
    c(out["ema20_gap"],p[-1]/ema-1 if ema else None)
    rsi=None
    if n>14:
        changes=np.diff(p)
        weight=np.r_[np.full(14,(13/14)**(n-15)),(13/14)**np.arange(n-16,-1,-1)]/14
        total=abs(changes)@weight
        rsi=100*(changes.clip(min=0)@weight)/total if total else 50.
    c(out["rsi14"],rsi)
    r=np.diff(np.log(p))
    ranges=np.log(high[-20:]/low[-20:])**2
    c(out["parkinson"],ranges.mean()/(4*log(2)) if n>=20 else None,"variance")
    c(out["width_ratio"],ranges[10:].mean()/ranges[:10].mean() if n>=20 else None)
    if n>20:
        v=r[-20:]
        c(out["lag1"],np.corrcoef(v[:-1],v[1:])[0,1])
        c(out["skew"],skew(v))
        c(out["excess"],kurtosis(v))
        signs=np.sign(v[1:])*np.sign(v[:-1])
        c(out["persistence"],(signs>0).sum()/np.count_nonzero(signs))
        c(out["reversals"],(signs<0).sum())
        expected="above" if p[-1]>high[-21:-1].max() else "below" if p[-1]<low[-21:-1].min() else "inside"
        require(out["breakout"]==expected,"Breakout")
    for h,trial in zip((1,5,15,30),out["moves"],strict=True):
        require(trial["minutes"]==h and trial["origin"]==(series[-h-1]["last_event"] if n>h else None),"Horizon")
        if n>h:
            levels=np.log(p[-h-1:])
            times=np.arange(h+1)
            c(trial["simple"],np.expm1(r[-h:].sum()))
            c(trial["change"],r[-h:].sum())
            c(trial["slope"],np.polyfit(times,levels,1)[0])
            c(trial["r2"],np.corrcoef(times,levels)[0,1]**2)
        ready=n>=h+21
        require(trial["reason"]==(None if ready else "warmup"),"Warmup")
        scale=sqrt(h/20)*np.linalg.norm(r[-20-h:-h]) if ready else None
        c(trial["scale"],scale)
        c(trial["score"],np.tanh(r[-h:].sum()/scale) if ready else None)


def counters(c,series,model,scenario,bars,samples,rows):
    asset=series["stream"]
    start=stamp(model["start"])
    contract={"CE":model["call"],"PE":model["put"],"future":"SIM:NIFTY-FUT-"+stamp(model["future_expiry"]).strftime("%Y%m%d")}
    require(series["contract"]==contract[asset] and series["expiry"]==model["future_expiry" if asset=="future" else "expiry"],"Activity identity")
    require(len(series["prior"])==10 and len(series["points"])==4*len(rows),"History size")
    dates=[start-timedelta(days=j) for j in range(14,0,-1) if (start-timedelta(days=j)).weekday()<5]
    def draws(day):
        return [int(digest(["activity-v1",contract[asset],day.date().isoformat(),i])[:8],16) for i in range(4*len(rows))]
    def lots(numbers):
        return np.array([8+v%13+abs(i//4-30)//6 for i,v in enumerate(numbers)])
    prior=[]
    for day,item in zip(dates,series["prior"],strict=True):
        require(stamp(item["start"])==day and day+60*MINUTE==stamp(item["available"])<=start,"Late evidence")
        prior.append(lots(draws(day)).reshape(-1,4).sum(axis=1))
        c(item["lots"],prior[-1])
    numbers=draws(start)
    size=lots(numbers)
    if scenario=="surge" and asset!="PE":
        size[116:120]*=8
    counter=np.cumsum(size)
    if scenario=="reset" and asset=="future" and len(size)>67:
        counter[67:]-=counter[66]
    initial={"future":90000,"CE":60000,"PE":62000}[asset]
    c(series["initial_oi"],initial)
    oi=initial+np.cumsum([(v//13)%(2*int(q)+1)-q for v,q in zip(numbers,size)])
    values=[s[asset]["value"] for s in samples]
    for i,event in enumerate(series["points"]):
        mark=samples[i][asset]
        receipt=stamp(mark["received"])+timedelta(milliseconds=40)
        absent=receipt>start+(i//4+1)*MINUTE or (asset=="future" and i==67 and scenario=="late")
        require((event is None)==absent,"Counter cutoff")
        if not absent:
            require(stamp(event["event"])==start+i*STEP and stamp(event["received"])==receipt,"Print time")
            c([event["counter"],event["oi"],event["price"]],[counter[i],oi[i],values[i]])
    observed=np.array([0]+[p["counter"] if p else np.nan for p in series["points"]])
    changes=np.diff(observed)
    per=changes.reshape(-1,4)
    reset=(per<0).any(axis=1)
    gap=np.isnan(per).any(axis=1)
    totals=per.sum(axis=1)
    for n,row in enumerate(rows,1):
        state=next(s for s in row["activity"] if s["stream"]==asset)
        for width,key in [(1,"one"),(5,"five")]:
            x=state[key]
            region=slice(n-width,n)
            reason="warmup" if n<width else "missing_counter" if gap[region].any() else "counter_reset" if reset[region].any() else None
            require(x["reason"]==reason,"Counter error status")
            if reason:
                require(all(x[k] is None for k in ("lots","relative","expected","percentile","z")),"Spurious volume")
                continue
            actual=totals[region].sum()
            usual=np.array(prior)[:,region].sum(axis=1)
            c([x[k] for k in ("lots","expected","relative","z","percentile")],
              [actual,usual.mean(),actual/usual.mean(),(actual-usual.mean())/usual.std(),(usual<=actual).mean()])
        ok=not (gap|reset)[:n].any()
        c(state["vwap"],np.average(values[:4*n],weights=size[:4*n]) if ok else None)
        c(state["acceleration"],totals[n-1]-totals[n-2] if n>=2 and not (gap|reset)[n-2:n].any() else None)
        now,prev=series["points"][4*n-1],series["points"][4*n-5] if n>1 else {"oi":initial}
        diff=now["oi"]-prev["oi"] if now and prev else None
        c(state["oi"],now["oi"] if now else None)
        c(state["oi_change"],diff)
        joint=None
        if n>1 and diff is not None and bars[n-1][asset] and bars[n-2][asset]:
            labels={1:"up",0:"flat",-1:"down"}
            joint=labels[np.sign(bars[n-1][asset]["last"]-bars[n-2][asset]["last"])]+" / "+labels[np.sign(diff)]
        require(state["joint"]==joint,"Incorrect price/OI state")

def verify(raw,paired,scenario,n,checks):
    c=checks.close
    body=raw["body"]
    a,b,bars=body["activity"],body["study"],body["bars"]
    rows=b["history"]
    tape=paired["body"]
    model=tape["model"]
    require(digest({"kind":"monument_intraday_v1","body":tape})==paired["id"],"Tape integrity")
    require(digest({"kind":"monument_momentum_v1","body":body})==raw["id"],"Activity integrity")
    require(b["classification"]=="synthetic-activity" and b["execution"]=="disabled" and b["signal"]=="NO SIGNAL","Boundary")
    require(b["request"]==dict(minute=n,tape=paired["id"],scenario=scenario) and b["model"]==model and
            b["anchor"]==tape["request"]["anchor"] and a["start"]==model["start"],"Tape link")
    require(len(rows)==len(bars)==n and b["as_of"]==bars[-1]["end"] and bars==tape["series"]["minutes"][:n],"Prefix")
    require([s["stream"] for s in a["series"]]==["future","CE","PE"],"Streams")
    samples=tape["samples"][:4*n]
    for s in a["series"]:
        counters(c,s,model,scenario,bars,samples,rows)
    previous={}
    basis=None
    for i,(row,bar) in enumerate(zip(rows,bars,strict=True)):
        receipts=[stamp(bar[k]["received"]) for k in ("spot","future","CE","PE") if bar[k]]
        receipts+=[stamp(p["received"]) for s in a["series"] for p in s["points"][4*i:4*i+4] if p]
        require(row["minute"]==i+1 and row["end"]==bar["end"] and
                stamp(row["received"])==max(receipts)<=stamp(row["end"]),"Receipt time")
        for asset in ("spot","future"):
            strength(c,[v[asset] for v in bars[:i+1]],a[asset],row[asset])
        s,f=bar["spot"]["last"],bar["future"]["last"]
        event=stamp(bar["spot"]["last_event"])
        years=(stamp(model["future_expiry"])-event).total_seconds()/YEAR
        c(row["annual_basis"],(f/s-1)/years)
        c(row["basis_change"],f-s-basis if basis is not None else None)
        basis=f-s
        c(row["basis"],basis)
        scores=[row[k]["moves"][1]["score"] for k in ("spot","future")]
        vol=row["activity"][0]["five"]["relative"]
        confirm=("warmup" if i<25 else "activity_unavailable" if vol is None else
                 "mixed" if np.prod(scores)<=0 else "thin" if vol<1 else "positive" if scores[0]>0 else "negative")
        require(row["confirmation"]==confirm,"Confirmation")
        t=(stamp(model["expiry"])-event).total_seconds()/YEAR
        vol,q=model["option_vol"],model["dividend"]
        d1=(log(s/model["strike"])+(model["rate"]-q+vol**2/2)*t)/(vol*sqrt(t))
        for side,p in zip(("CE","PE"),row["premiums"],strict=True):
            last=bar[side]["last"] if bar[side] else None
            d=exp(-q*t)*(ndtr(d1)-(side=="PE")) if last else None
            gamma=exp(-q*t-d1*d1/2)/(s*vol*sqrt(2*pi*t)) if last else None
            prev,old,delta=previous.get(side,(None,None,None))
            change=last-prev if last and prev else None
            reason="price_gap" if not last else "warmup" if not i else "prior_gap" if not prev else "small_delta" if abs(delta)<.01 else None
            require(p["reason"]==reason and p["side"]==side,"Premium availability")
            c(p["last"],last)
            c(p["delta"],d)
            c(p["absolute_delta"],abs(d) if last else None)
            c(p["gamma"],gamma)
            c(p["prior_delta"],delta)
            c(p["change"],change)
            c(p["simple"],change/prev if change is not None else None)
            c(p["acceleration"],change-old if change is not None and old is not None else None)
            c(p["residual"],change-delta*(s-bars[i-1]["spot"]["last"]) if change is not None else None)
            c(p["equivalent"],change/delta if reason is None else None)
            previous[side]=(last,change,d)


def audit(profiles):
    copies=[folder/str(width) for folder in profiles for width in (1440,1920,1366)]
    def get(label):
        data=[p.with_name(p.name+"-"+label+".json").read_bytes() for p in copies]
        require(len(set(data))==1,"Different desktop exports for "+label)
        return json.loads(data[0])
    paired=get("tape")
    checks=Checks()
    ids={}
    baseline=None
    for case in ("normal","surge","reset","late","full"):
        raw=get("momentum-"+case)
        n=60 if case=="full" else 30
        verify(raw,paired,"normal" if n==60 else case,n,checks)
        rows=raw["body"]["study"]["history"]
        ids[case]=raw["id"]
        if baseline is None:
            baseline=rows
        cut=30 if case=="full" else 29 if case=="surge" else 16
        require(rows[:cut]==baseline[:cut],"Information before shock")
        for x,y in zip(rows,baseline):
            require(all(x[k]==y[k] for k in ("spot","future","basis","premiums")),"Price effects")
    return dict(comparisons=checks.count,maximum=checks.worst,copies=len(copies),ids=ids)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles",type=Path,nargs="+")
    print(json.dumps(audit(parser.parse_args().profiles)))
