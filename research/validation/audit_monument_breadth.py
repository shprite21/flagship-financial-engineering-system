"""Reconcile paired desktop breadth exports directly from prints without importing the engine."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def audit(anchor, full, gap):
    errors, results = [], {}
    def compare(values, **expected):
        for key, value in expected.items():
            if value is None or isinstance(value,(str,bool,int)):
                require(values[key] == value, f"Wrong {key}")
            else:
                require(values[key] is not None and type(values[key]) in (float,int),f"Expected numeric {key}")
                errors.append(abs(value-values[key]))

    require(anchor["id"] == digest(dict(kind="monument_chain_v1",body=anchor["body"])), "Bad snapshot")
    chain=anchor["body"]["result"]
    cutoff=datetime.fromisoformat(chain["cutoff"])
    start=cutoff-timedelta(minutes=5)
    expected_weights=np.array([1000,850,750,650,550,450,400,310]+[120]*42)/10000
    for late,saved in enumerate([full,gap]):
        b=saved["body"]
        require(saved["id"]==digest(dict(kind="monument_breadth_v1",body=b)), "Invalid breadth ID")
        require(b["snapshot"]==anchor and b["request"]==dict(anchor=anchor["id"],late=bool(late)), "Wrong anchor")
        require(b["execution"]=="disabled" and b["signal"]=="NO SIGNAL" and b["classification"]=="synthetic-breadth"
                and b["source"]==full["body"]["source"], "Inconsistent scope")
        for case,k,expected_up in zip(b["cases"],["broad","concentrated"],[42,8],strict=True):
            u,r=case["inputs"],case["result"]
            require(case["shape"]==k and u["cutoff"]==r["end"]==chain["cutoff"]
                    and datetime.fromisoformat(r["start"])==start, "Wrong interval")
            require(len(u["members"])==50 and len(r["members"])==50, "Missing member")
            require(u["index_end"]==chain["spot"]["value"],"Different index")
            raw_return=(u["index_end"]-u["index_start"])/u["index_start"]
            errors.append(abs(raw_return-.005))
            price=np.full((50,20),np.nan)
            qty=np.zeros((50,20))
            groups=[]
            for i,(m,row) in enumerate(zip(u["members"],r["members"],strict=True)):
                symbol=f"SIM-{i+1:02}"
                sector=["FINANCE","TECH","INDUSTRY","ENERGY","CONSUMER"][i%5]
                require(m["symbol"]==symbol and m["sector"]==sector and datetime.fromisoformat(m["known"])<=start
                        and datetime.fromisoformat(m["valid_from"])<=start<cutoff<datetime.fromisoformat(m["valid_until"]),
                        "Universe unavailable")
                groups.append(sector)
                missing=late and i==0
                require(len(m["prints"])==(19 if missing else 20),"Wrong print coverage")
                for j,t in enumerate(m["prints"]):
                    expected_time=cutoff-timedelta(seconds=571-30*j)
                    require(t["sequence"]==j+1 and datetime.fromisoformat(t["event"])==expected_time
                            and datetime.fromisoformat(t["received"])==expected_time+timedelta(milliseconds=40+i),
                            "Clock mismatch")
                    price[i,j],qty[i,j]=t["price"],t["quantity"]
                require(price[i,9]==m["start_price"] and m["float_shares"]*m["start_price"]==round(expected_weights[i]*1e9)
                        and m["cash_per_share"]==(.5 if i==3 else 0.),"Opening weight or cash mismatch")
                compare(row,symbol=symbol,source=digest(m),weight=expected_weights[i],sector=sector,start=price[i,9],
                        cash=m["cash_per_share"]/price[i,9]*expected_weights[i],reason="missing_trade" if missing else None)
                if missing:
                    require(all(row[f] is None for f in ["volume","last","vwap","mean_close","relative_volume",
                                                         "contribution","change","above_mean","above_vwap","high","low"]),
                            "Partial mark substituted")
            if late:
                original=full["body"]["cases"][int(k=="concentrated")]
                require(r["history"][:-1]==original["result"]["history"][:-1],"Earlier values rewritten")
                for m,prev in zip(u["members"],original["inputs"]["members"],strict=True):
                    require(m==dict(prev,prints=prev["prints"][:len(m["prints"])]),"Other inputs changed")
            final=price[:,-1]
            present=np.isfinite(final)
            weights=expected_weights
            returns=(final-price[:,9])/price[:,9]
            parts=weights*returns
            vwap=np.average(price[:,10:],axis=1,weights=qty[:,10:])
            ma=price[:,11::2].mean(axis=1)
            rv=qty[:,10:].sum(axis=1)/qty[:,:10].sum(axis=1)
            high=final>price[:,:10].max(axis=1)
            low=final<price[:,:10].min(axis=1)
            for i in np.flatnonzero(present):
                compare(r["members"][i], last=final[i],change=returns[i],contribution=parts[i],
                        volume=int(qty[i,10:].sum()),vwap=vwap[i],relative_volume=rv[i],mean_close=ma[i],
                        above_vwap=bool(final[i]>vwap[i]),above_mean=bool(final[i]>ma[i]),high=bool(high[i]),low=bool(low[i]))
            for g,name in zip([r["total"],*r["sectors"]],["ALL",*sorted(set(groups))],strict=True):
                group=np.ones(50,dtype=bool) if name=="ALL" else np.array(groups)==name
                obs=group&present
                x,w=returns[obs],weights[obs]
                a,d=int(sum(x>0)),int(sum(x<0))
                compare(g,name=name,weight=weights[group].sum(),covered=w.sum(),expected=int(group.sum()),observed=len(x),
                        advances=a,declines=d,unchanged=len(x)-a-d,contribution=x@w)
                if np.any(group&~present):
                    require(all(g[n] is None for n in ["net_fraction","weighted_net","ratio","weighted_return",
                        "equal_return","dispersion","weighted_dispersion","above_vwap","above_mean","highs","lows",
                        "relative_volume"]), "Incomplete group normalized")
                else:
                    mean=np.average(x,weights=w)
                    compare(g,ratio=a/d if d else None,net_fraction=np.sign(x).mean(),
                            weighted_net=np.average(np.sign(x),weights=w),equal_return=x.mean(),weighted_return=mean,
                            dispersion=x.std(),weighted_dispersion=np.sqrt(np.average((x-mean)**2,weights=w)),
                            above_vwap=(final[obs]>vwap[obs]).mean(),above_mean=(final[obs]>ma[obs]).mean(),
                            highs=int(high[obs].sum()),lows=int(low[obs].sum()),relative_volume=rv[obs].mean())
            require(len(r["history"])==5 and r["total"]["advances"]==expected_up-late,"Wrong number of advances")
            for minute,h in enumerate(r["history"],1):
                x=price[:,9+2*minute]/price[:,9]-1
                require(datetime.fromisoformat(h["end"])==start+timedelta(minutes=minute),"History timestamp")
                compare(h,advances=int(sum(x>0)),declines=int(sum(x<0)),unchanged=int(sum(x==0)),
                        contribution=np.nansum(x*weights),covered=weights[np.isfinite(x)].sum())
            compare(r,index_return=raw_return,unobserved_weight=late*.1,weight_hhi=weights@weights,
                    cash_yield=.065*.5/500,top_eight_weight=.496,
                    top_eight_gross_share=None if late else abs(parts[:8]).sum()/abs(parts).sum(),
                    participation="incomplete" if late else "confirms" if expected_up>25 else "contradicts",
                    residual=raw_return-np.nansum(parts))
            if not late:
                errors.append(abs(parts.sum()-.005))
            results[k+("_late" if late else "")]=dict(covered=r["total"]["covered"],advances=r["total"]["advances"],
                mean=r["total"]["equal_return"],residual=r["residual"],gross=r["top_eight_gross_share"])
    require(np.isfinite(errors).all() and max(errors)<1e-9,"Numerical mismatch")
    return dict(anchor=anchor["id"],id=full["id"],late=gap["id"],source=full["body"]["source"],
                checks=len(errors),max_error=float(max(errors)),results=results)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles",type=Path,nargs="+")
    args=parser.parse_args()
    packages=[tuple((p/f"{w}-{key}.json").read_bytes() for key in ("anchor","breadth","breadth-late"))
              for p in args.profiles for w in (1440,1920,1366)]
    require(all(b==packages[0] for b in packages),"Inconsistent desktop exports")
    report=audit(*map(json.loads,packages[0]))
    print(json.dumps(dict(**report,copies=len(packages),digests=[sha256(b).hexdigest() for b in packages[0]]),sort_keys=True))
