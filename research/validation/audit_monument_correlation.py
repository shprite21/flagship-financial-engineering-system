"""Check the desktop exports with SciPy repricing and matrix operations, without engine imports."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from math import exp, log, sqrt
from pathlib import Path

import numpy as np
from scipy.optimize import brentq
from scipy.special import ndtr


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False).encode()).hexdigest()


def call_vols(q, spot, rate, end):
    event,receipt = (datetime.fromisoformat(q[k]) for k in ("event","received"))
    require(event<=receipt<=end and 0<q["bid"]<=q["ask"] and q["size"]>0 and
            q["ask"]-q["bid"]<=.05*(q["ask"]+q["bid"]), "Invalid call")
    age = (end-event).total_seconds()*1000
    t = (datetime.fromisoformat(q["expiry"])-end).total_seconds()/31536000
    strike = q["strike"]
    require(t>0 and strike==q["forward"] and abs(strike-spot*exp(rate*t))<1e-9, "Bad ATM reference")
    if age>3000:
        return age,None

    def price(sigma):
        st = sigma*sqrt(t)
        d1 = (log(spot/strike)+rate*t)/st+st/2
        return spot*ndtr(d1)-strike*exp(-rate*t)*ndtr(d1-st)

    return age,np.array([brentq(lambda s:price(s)-p,1e-7,3.,xtol=1e-14)
                         for p in (q["bid"],(q["bid"]+q["ask"])/2,q["ask"])])


def dispersion(w,x):
    return np.sqrt(np.average((x-np.average(x,weights=w))**2,weights=w))


def audit(anchor,export):
    total,worst=0,0.
    def close(got,expected):
        nonlocal total,worst
        diff=np.abs(np.asarray(got)-np.asarray(expected))
        require(np.shape(got)==np.shape(expected) and np.isfinite(diff).all() and np.max(diff)<1e-9,
                f"Numerical mismatch at comparison {total}, error {np.max(diff)}")
        total+=diff.size
        worst=max(worst,float(np.max(diff)))

    body=export["body"]
    study=body["study"]
    req=study["request"]
    require(anchor==body["snapshot"] and anchor["id"]==req["anchor"]==digest(dict(kind="monument_chain_v1",body=anchor["body"])),
            "Wrong chain")
    require(export["id"]==digest(dict(kind="monument_correlation_v1",body=body)) and
            (study["signal"],study["execution"],study["classification"])==("NO SIGNAL","disabled","synthetic-atm-proxy"),
            "Wrong identity or permissions")
    src=body["inputs"]
    members=body["universe"]["members"]
    end=datetime.fromisoformat(anchor["body"]["result"]["cutoff"])
    w=np.array([m["start_price"]*m["float_shares"] for m in members])
    w=w/w.sum()
    require(src["assets"]==study["assets"] and len(members)==len(src["assets"])==50 and
            len(src["history"])==26 and len(src["books"])==len(study["frames"])==6,"Coverage")
    close([a["weight"] for a in src["assets"]],w)
    sectors=np.array([m["sector"] for m in members])
    names=[m["symbol"] for m in members]
    for j,m in enumerate(members):
        require(names[j]==src["assets"][j]["symbol"] and sectors[j]==src["assets"][j]["sector"] and
                datetime.fromisoformat(m["known"])<=end-timedelta(minutes=25) and
                datetime.fromisoformat(m["valid_from"])<=end-timedelta(minutes=25)<end<datetime.fromisoformat(m["valid_until"]),
                "Member unavailable")
    prices=np.empty((26,50))
    for i,h in enumerate(src["history"]):
        at=end-timedelta(minutes=25-i)
        require(datetime.fromisoformat(h["end"])==at and len(h["values"])==50,"Grid")
        for j,mark in enumerate(h["values"]):
            if mark is None:
                require(i==25 and j==0 and req["stress"]=="late","Unexpected gap")
                prices[i,j]=np.nan
                continue
            require(at-timedelta(seconds=3)<=datetime.fromisoformat(mark["event"])<=datetime.fromisoformat(mark["received"])<=at,
                    "Late spot")
            prices[i,j]=mark["price"]
            if i>15:
                trade=members[j]["prints"][2*(i-15)-1]
                require(all(trade[k]==mark[k] for k in mark),"Print mismatch")

    for i,(book,f) in enumerate(zip(src["books"],study["frames"],strict=True)):
        at=end-timedelta(minutes=5-i)
        require(f["end"]==book["end"]==src["history"][i+20]["end"] and f["start"]==src["history"][i]["end"] and
                f["inputs"]==digest(dict(weights=src["assets"],prices=src["history"][i:i+21],quotes=book)),"Clock or digest")
        late=i==5 and req["stress"]=="late"
        gap=late or (i==5 and req["stress"]=="stale")
        invalid=i==5 and req["stress"]=="high_index"
        risk=f["risk"]
        window=prices[i:i+21]
        if late:
            require(risk["missing"]==[names[0]] and f["matrix"] is None and risk["variance"] is None,"Partial risk")
            close(risk["coverage"],1-w[0])
        else:
            returns=np.diff(window,axis=0)/window[:-1]
            cov=np.cov(returns.T)
            close(risk["direct_sample_variance"],np.var(returns@w,ddof=1))
            if req["shrink"]:
                cov[~np.eye(len(w),dtype=bool)]*=.75
            sigma=np.sqrt(cov.diagonal())
            corr=cov/np.outer(sigma,sigma)
            close(f["matrix"]["covariance"],cov)
            close(f["matrix"]["correlation"],corr)
            close(risk["stock_sigma"],sigma)
            close(risk["rank"],np.linalg.matrix_rank(corr))
            close(risk["min_eigenvalue"],np.linalg.eigvalsh(corr).min())
            close(risk["variance"],w@cov@w)
            close(risk["diagonal"],w**2@np.diag(cov))
            close(risk["cross"],w@cov@w-w**2@np.diag(cov))
            close(risk["average"],risk["cross"]/((w@sigma)**2-risk["diagonal"]))
            ret=window[-1]/window[0]-1
            for g in [risk,*risk["sectors"]]:
                mask=sectors==g["name"] if g is not risk else np.ones(len(w),dtype=bool)
                close(g["volatility_dispersion"],dispersion(w[mask],sigma[mask]))
                close(g["return_dispersion"],dispersion(w[mask],ret[mask]))
        marks={}
        spot=dict(zip(names,window[-1],strict=True),INDEX=book["spot"])
        for q in book["calls"]:
            k=(q["symbol"],q["expiry"])
            require(k not in marks,"Duplicate quote")
            marks[k]=call_vols(q,spot[k[0]],book["rate"],at)
        near,far=book["near"],book["far"]
        days=lambda expiry:(datetime.fromisoformat(expiry)-at).total_seconds()/86400
        require(0<days(near)<12<days(far) and len(f["terms"])==3,"Unbracketed maturity")
        for j,t in enumerate(f["terms"]):
            target=days(t["expiry"])
            close(target,[days(near),12.,days(far)][j])
            require(t["interpolated"]==(j==1),"Maturity label")
            ivs=[]
            ages=[]
            for name in ["INDEX",*names]:
                keys=[near,far] if j==1 else [t["expiry"]]
                fitted=[marks.get((name,k),(None,None)) for k in keys]
                ages.extend(a for a,_ in fitted if a is not None)
                if any(v is None for _,v in fitted):
                    require(gap and name==names[0],"Unexpected missing quote")
                    ivs.append(None)
                elif j==1:
                    ivs.append(np.array([sqrt(np.interp(12.,[days(near),days(far)],
                        [v[l]**2*days(k) for k,(_,v) in zip(keys,fitted)])/12.) for l in range(3)]))
                else:
                    ivs.append(fitted[0][1])
            close([t["age_min_ms"],t["age_max_ms"]],[min(ages),max(ages)])
            close(t["index_iv"],ivs[0])
            close(t["stock_ivs"][int(gap):],ivs[1+int(gap):])
            close(t["coverage"],1-w[0] if gap else 1.)
            require(t["observed"]==50-int(gap),"Wrong observed count")
            if gap:
                require(t["excluded"]==[dict(name=names[0],reason="missing" if late else "stale")] and
                        t["stock_ivs"][0] is None and t["flags"]==["incomplete"] and
                        all(t[k] is None for k in ("raw","implied","spread","matched_realized","weighted_iv")),"Partial estimate")
                continue
            bid,mid,ask=np.array(ivs[1:]).T
            def rho(index,exposure):
                diag=exposure@exposure
                return (index**2-diag)/(exposure.sum()**2-diag)
            x=w*mid
            index=ivs[0]
            diag=x@x
            den=x.sum()**2-diag
            expected=rho(index[1],x)
            realized=(x@corr@x-diag)/den
            for key,val in dict(diagonal=diag,cross=index[1]**2-diag,denominator=den,raw=expected,
                                matched_realized=realized,weighted_iv=x.sum(),bid_scenario=rho(index[0],w*ask),
                                ask_scenario=rho(index[2],w*bid),equal_weight=rho(index[1],mid/len(w))).items():
                close(t[key],val)
            if invalid:
                require(expected>1 and "non_psd_uniform" in t["flags"] and t["implied"] is t["spread"] is None,"Invalid proxy")
            else:
                close(t["implied"],expected)
                close(t["spread"],expected-realized)
            for g in t["sectors"]:
                mask=sectors==g["name"]
                close(g["weight"],w[mask].sum())
                close(g["average_iv"],np.average(mid[mask],weights=w[mask]))
                close(g["dispersion"],dispersion(w[mask],mid[mask]))

    sim=req["simulation"]
    curve=study["curve"]
    n=sim["names"]
    stock=sim["volatility_pct"]/100
    if n==1:
        require(curve["lower"] is curve["rho"] is None and curve["sensitivity"]==[],"Single stock")
        close(curve["sigma"],stock)
    else:
        lower=-1/(n-1)
        close(curve["lower"],lower)
        close(curve["rho"],lower if sim["rho_bp"] is None else sim["rho_bp"]/10000)
        require(len(curve["sensitivity"])==101,"Curve missing")
        close([p[0] for p in curve["sensitivity"]],np.linspace(lower,1,101))
        for r,s in [*curve["sensitivity"],(curve["rho"],curve["sigma"])]:
            cov=stock**2*((1-r)*np.eye(n)+r*np.ones((n,n)))
            close(s**2,np.mean(cov))
            require(s>=0,"Negative volatility")
    return dict(id=export["id"],comparisons=total,max_abs=worst)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles",type=Path,nargs="+")
    args=parser.parse_args()
    results={}
    signatures={}
    for profile in args.profiles:
        for width in ("1440","1920","1366"):
            anchor=json.loads((profile/(width+"-anchor.json")).read_bytes())
            for case in ("base","shrink","concentrated","stale","late","high_index","bound","single"):
                raw=(profile/(width+"-correlation-"+case+".json")).read_bytes()
                signature=sha256(raw).hexdigest()
                if case in results:
                    require(signature==signatures[case],"Desktop exports differ")
                    continue
                signatures[case]=signature
                saved=json.loads(raw)
                r=saved["body"]["study"]["request"]
                stress=case if case in ("stale","late","high_index") else "base"
                require(r["stress"]==stress and r["shrink"]==(case!="base") and
                        r["shape"]==("broad" if case in ("base","shrink") else "concentrated") and
                        r["simulation"]==dict(names=1 if case=="single" else 50,volatility_pct=25,
                                              rho_bp=None if case in ("bound","single") else 4000),"Wrong experiment")
                results[case]=audit(anchor,saved)
    print(json.dumps(dict(copies=len(args.profiles)*3,results=results,sha256=signatures,
                          comparisons=sum(r["comparisons"] for r in results.values()),
                          max_abs=max(r["max_abs"] for r in results.values())),sort_keys=True))


if __name__=="__main__":
    main()
