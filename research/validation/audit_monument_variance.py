"""Recompute the registered variance walk-forward experiment without loading the engine."""
import argparse
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
from math import erfc,log,sqrt
from pathlib import Path

import numpy as np
from scipy.special import erfinv

ARMS=["last","historical","ewma","garch","har","iv","har_iv","regime",
      "correlation","spread","divergence","joint","bracket"]
NAMES=[f"SIM-{i:02}" for i in range(1,51)]
HAR=["rv","week","month"]
IV=HAR+["implied"]
COLS={"har":HAR,"har_iv":IV,"regime":IV+["dispersion","high"],
      "correlation":IV+["rho"],"spread":IV+["spread"],"divergence":IV+["divergence"],
      "joint":IV+["rho","spread","divergence"],
      "bracket":HAR+["bracket_iv","bracket_rho","bracket_spread","bracket_divergence"]}
WEIGHTS=np.array([1000,850,750,650,550,450,400,310]+[120]*42)/10000
START=datetime(2025,9,1,10,tzinfo=timezone.utc)
CLOCK=[START+timedelta(days=i) for i in range(450) if i%7<5]


def require(ok,why):
    if not ok:
        raise ValueError(why)


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False).encode()).hexdigest()


def stamp(s):
    t=datetime.fromisoformat(s)
    require(t.utcoffset()==timedelta(0),"Expected UTC")
    return t


class Checks:
    def __init__(self):
        self.count=0
        self.worst={}

    def close(self,got,expected,kind="data"):
        if expected is None:
            require(got is None,"Unexpected estimate")
            return
        a,b=np.asarray(got,float),np.asarray(expected,float)
        require(a.shape==b.shape and np.isfinite(a).all() and np.isfinite(b).all(),"Nonfinite or wrong shape")
        diff=float(np.max(np.abs(a-b)))
        self.worst[kind]=max(self.worst.get(kind,0.),diff)
        self.count+=b.size
        tolerance=dict(data=1e-9,variance=1e-12,fit=2e-7,loss=1e-6)[kind]
        require(diff<tolerance,f"{kind} discrepancy {diff} at comparison {self.count}")


def inputs(body,scenario,check):
    days=body["days"]
    require(len(days)==320 and body["members"]==NAMES and
            stamp(body["known_from"])<=stamp(body["effective_from"])<CLOCK[0] and
            stamp(body["effective_until"])>CLOCK[319],"Coverage")
    check(body["weights"],WEIGHTS)
    initial=np.full(50,100.)
    returns=[]
    rows=[]
    for i,d in enumerate(days):
        end=CLOCK[i]
        require(d["number"]==i+1 and stamp(d["end"])==end and stamp(d["event"])==end-timedelta(seconds=1)
                and stamp(d["event"])<=stamp(d["received"])<=end,"Clock")
        require([stamp(t) for t in d["marks"]]==[end-timedelta(minutes=m,seconds=1) for m in range(375,-1,-15)],"Grid")
        index=d["index"]
        require(len(index)==27 and index[0]==(days[i-1]["index"][-1] if i else 25000.),"Price continuity")
        r=[log(b/a) for a,b in zip(index,index[1:])]
        rv=sum(x*x for x in r)
        values=np.array(d["members"])
        change=values/initial-1
        check(change@WEIGHTS,index[-1]/index[0]-1)
        initial=values
        returns.append(change)
        corr=np.corrcoef(np.array(returns[-20:]).T) if i>=19 else None
        missing=scenario=="late" and (i+1)%8==0
        require(stamp(d["quote_event"])==end-timedelta(milliseconds=250),"Quote event")
        require(len(d["quote_received"])==51 and len(d["calls"])==3,"Book length")
        for j,t in enumerate(d["quote_received"]):
            require((t is None)==(missing and j==1) and
                    (t is None or stamp(d["quote_event"])<=stamp(t)<=end),"Receipt timing")
        books=[]
        for j,c in enumerate(d["calls"]):
            require(stamp(c["expiry"])==end+(CLOCK[i+1]-end)*(.5+j*.5) and len(c["mid"])==51,
                    "Maturity")
            require(all((x is None)==(missing and k==1) and (x is None or 0<x<1/1.01)
                        for k,x in enumerate(c["mid"])),"Premium availability")
            books.append(8*erfinv(np.array(c["mid"],float))**2)
        left,right=books[0],books[2]
        require(not np.any(right<left),"Decreasing total variance")
        def proxy(variance):
            if missing:
                return variance[0],None,None,None
            x=WEIGHTS*np.sqrt(variance[1:])
            pair=np.outer(x,x)
            np.fill_diagonal(pair,0.)
            implied=(variance[0]-x@x)/pair.sum()
            spread=implied-np.average(corr,weights=pair) if corr is not None else None
            require(-1/49<=implied<=1,"Invalid common correlation")
            return variance[0],implied,spread,x.sum()-sqrt(variance[0])
        v,rho,gap,div=proxy(books[1])
        bv,br,bg,bd=proxy((left+right)/2)
        trailing=[o["rv"] for o in rows]
        rows.append(dict(number=i+1,end=d["end"],rv=rv,overnight=r[0]**2,squared=sum(r)**2,
            dispersion=np.sqrt(WEIGHTS@(change-WEIGHTS@change)**2),
            week=np.mean(trailing[-4:]+[rv]) if i>=4 else None,
            month=np.mean(trailing[-21:]+[rv]) if i>=21 else None,
            high=bool(rv>np.median(trailing[-60:])) if i>=60 else None,
            missing=["SIM-01"] if missing else [],coverage=.9 if missing else 1.,implied=v,rho=rho,
            spread=gap,divergence=div,bracket_iv=bv,bracket_rho=br,bracket_spread=bg,bracket_divergence=bd))
    return rows


def garch(train,fit,check):
    # Check variance targeting, the conditional likelihood and local optimality in
    # the feasible triangle independently of the production optimizer and filter.
    data=np.array([o["squared"] for o in train])
    level=data.mean()
    alpha,beta=fit["alpha"],fit["beta"]
    require(min(alpha,beta)>=0 and alpha+beta<=.99500001,"Persistence")
    check(fit["target"],level,"variance")
    check(fit["omega"],level*(1-alpha-beta),"variance")
    def likelihood(a,b):
        h=level
        losses=[]
        for value in data:
            losses.append(log(h)+value/h)
            h=(1-a-b)*level+a*value+b*h
        return np.mean(losses),h
    loss,h=likelihood(alpha,beta)
    check(fit["next_variance"],h,"variance")
    check(fit["formation_qlike"],loss,"loss")
    for da,db in ((1,0),(-1,0),(0,1),(0,-1),(1,-1),(-1,1)):
        a,b=alpha+1e-5*da,beta+1e-5*db
        if min(a,b)>=0 and a+b<=.99500001:
            require(likelihood(a,b)[0]>=loss-1e-8,"GARCH feasible perturbation improved likelihood")
    return h


def regressions(train,fit,check):
    results={}
    require([f["model"] for f in fit["fits"]]==list(COLS),"Wrong regressors")
    for saved in fit["fits"]:
        name=saved["model"]
        columns=COLS[name]
        start=60 if name=="regime" else 21
        pairs=[([train[i][k] for k in columns],train[i+1]["rv"]) for i in range(start,len(train)-1)
               if all(train[i][k] is not None for k in columns)]
        require(saved["columns"]==columns and saved["samples"]==len(pairs)>=60 and not saved["reason"],"Training coverage")
        x,y=map(np.array,zip(*pairs))
        check(saved["means"],x.mean(axis=0))
        check(saved["scales"],x.std(axis=0))
        design=np.column_stack((np.ones(len(x)),(x-x.mean(axis=0))/x.std(axis=0)))
        q,r=np.linalg.qr(design)
        coefs=np.linalg.solve(r,q.T@y)
        check(saved["condition"],np.linalg.cond(design),"fit")
        check(saved["coefficients"],coefs,"fit")
        check(saved["residual_rmse"],np.sqrt(np.mean((design@coefs-y)**2)),"variance")
        results[name]=(coefs,x.mean(axis=0),x.std(axis=0))
    return results


def evaluate(body,obs,check):
    study=body["study"]
    req=study["request"]
    require(len(study["matches"])==160 and len(study["formations"])==8,"Forecast count")
    prefix=digest(["variance-input-v1",req["window"]])
    losses=[]
    errors=[]
    for i,d in enumerate(body["days"][:-1]):
        prefix=digest([prefix,d])
        if i<159:
            continue
        j=i-159
        row=study["matches"][j]
        p=row["issue"]
        target=obs[i+1]
        current=obs[i]
        if j%20==0:
            fit=study["formations"][j//20]
            first=j if req["window"]=="rolling" else 0
            train=obs[first:i+1]
            require(fit["last"]==i+1 and fit["first"]==first+1 and stamp(fit["through"])==CLOCK[i],"Fit transfer")
            h=garch(train,fit["garch"],check)
            regress=regressions(train,fit,check)
            e=np.mean([o["squared"] for o in train[:5]])
            for r in train[5:]:
                e=.94*e+.06*r["squared"]
        require(row["id"]==digest(dict(kind="monument_variance_issue_v1",body=p)) and
                p["formation"]==digest(fit) and p["inputs"]==prefix and p["source"]==study["source"] and
                p["protocol"]==study["protocol"] and stamp(p["issued"])==CLOCK[i] and stamp(p["due"])==CLOCK[i+1]
                and row["split"]==("validation" if j<80 else "reserved"),"Forecast lineage")
        for k,v in current.items():
            actual=p["observation"][k]
            if k in ("end","number","high","missing"):
                require(actual==v,"Observation labels")
            else:
                check(actual,v)
        check(row["realized"],target["rv"],"variance")
        check(row["overnight"],target["overnight"],"variance")
        expected=dict(last=current["rv"],historical=current["month"],ewma=e,garch=h,iv=current["implied"])
        for name,(coefficients,means,scales) in regress.items():
            values=[current[k] for k in COLS[name]]
            expected[name]=None if None in values else coefficients@np.r_[1.,(values-means)/scales]
        losses.append([])
        errors.append([])
        for estimate,loss,key in zip(p["estimates"],row["losses"],ARMS,strict=True):
            require(estimate["model"]==loss["model"]==key,"Trial order")
            v=expected[key]
            reason="missing_feature" if v is None else "outside_variance_domain" if not 1e-16<v<=1 else None
            require(estimate["reason"]==reason,"Eligibility")
            if reason is None:
                check(estimate["variance"],v,"variance")
                check(estimate["sigma"],sqrt(v))
                error=v-target["rv"]
                score=log(v)+target["rv"]/v
                check(loss["error"],error,"variance")
                check(loss["qlike"],score,"loss")
            else:
                require(estimate["variance"] is estimate["sigma"] is loss["qlike"] is loss["error"] is None,"Filled failure")
                score=error=np.nan
            losses[-1].append(score)
            errors[-1].append(error)
        require(row["common"]==np.isfinite(losses[-1]).all(),"Common dates")
        e=.94*e+.06*target["squared"]
        g=fit["garch"]
        h=g["omega"]+g["alpha"]*target["squared"]+g["beta"]*h
    return np.asarray(losses),np.asarray(errors)


def interval(values,size):
    # Concatenate sampled circular blocks, then truncate the final block.
    rng=np.random.default_rng(41973)
    n=len(values)
    starts=rng.integers(0,n,(1000,(n+size-1)//size))
    tiled=np.r_[values,values]
    samples=np.concatenate([tiled[column[:,None]+np.arange(size)] for column in starts.T],axis=1)
    return np.percentile(samples[:,:n].mean(axis=1),[2.5,97.5])


def compare(study,obs,losses,errors,check):
    counts=[]
    for i,s in enumerate(study["summary"]):
        require(s["split"]==("validation" if i==0 else "reserved") and s["matched"]==80,"Split")
        lo=i*80
        loss=losses[lo:lo+80]
        err=errors[lo:lo+80]
        high=np.array([r["high"] for r in obs[159+lo:239+lo]])
        common=np.isfinite(loss).all(axis=1)
        counts.append(int(common.sum()))
        require(s["high"]==(common&high).sum() and s["common"]==common.sum(),"Regime coverage")
        for j,(item,model) in enumerate(zip(s["scores"],ARMS,strict=True)):
            ref=2 if j<8 else 6
            require(item["model"]==model and item["reference"]==ARMS[ref] and
                    item["eligible"]==np.isfinite(loss[:,j]).sum() and item["common"]==common.sum(),"Wrong denominator")
            check(item["available_qlike"],np.nanmean(loss[:,j]),"loss")
            check(item["qlike"],loss[common,j].mean(),"loss")
            check(item["high"],loss[common&high,j].mean(),"loss")
            check(item["low"],loss[common&~high,j].mean(),"loss")
            check(item["bias"],err[common,j].mean(),"variance")
            check(item["mae"],np.abs(err[common,j]).mean(),"variance")
            pair=item["paired"]
            diff=loss[:,j]-loss[:,ref]
            idx=np.flatnonzero(np.isfinite(diff))
            x=diff[idx]
            require(pair["count"]==len(x),"Paired count")
            check(pair["delta"],x.mean(),"loss")
            reason="benchmark" if j==ref else "short_sample" if len(x)<60 else (
                   "nonconsecutive" if np.any(np.diff(idx)!=1) else None)
            require(pair["reason"]==reason,"HAC continuity")
            if reason:
                require(all(pair[k] is None for k in ("block5","block10","hac","p_value","adjusted")),"Unsupported inference")
            else:
                n=len(x)
                weights=np.maximum(0,1-np.abs(np.subtract.outer(idx,idx))/6)
                z=x-x.mean()
                se=sqrt(z@weights@z)/n
                check(pair["hac"],x.mean()+np.array([-1,1])*1.959963984540054*se,"loss")
                p=erfc(abs(x.mean())/se/sqrt(2))
                check(pair["p_value"],p,"loss")
                check(pair["adjusted"],min(1,p*96*sum(1/k for k in range(1,97))),"loss")
                for length in (5,10):
                    check(pair["block"+str(length)],interval(x,length),"loss")
    require(len(counts)==2,"Missing summary")
    return counts


def audit(data):
    b=data["body"]
    s=b["study"]
    require(data["id"]==digest(dict(kind="monument_variance_study_v1",body=b)) and
            digest(b["design"])=="c776bd9c764244768f87ca1ef467063a56cbed41f88b380e2f304039abb4d828" and
            s["protocol"]==digest(dict(kind="monument_variance_protocol_v1",body=b["design"])) and
            (s["signal"],s["execution"],s["classification"])==("NO SIGNAL","disabled","synthetic-walk-forward"),"Study identity")
    check=Checks()
    obs=inputs(b,s["request"]["scenario"],check.close)
    losses,errors=evaluate(b,obs,check.close)
    counts=compare(s,obs,losses,errors,check.close)
    return dict(id=data["id"],common=counts,comparisons=check.count,max_abs=check.worst)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles",type=Path,nargs="+")
    args=parser.parse_args()
    cases={}
    for window in ("rolling","expanding"):
        for scenario in ("complete","late"):
            key=window+"-"+scenario
            for profile in args.profiles:
                for width in ("1440","1920","1366"):
                    raw=(profile/(width+"-variance-"+key+".json")).read_bytes()
                    signature=sha256(raw).hexdigest()
                    if key in cases:
                        require(signature==cases[key]["sha256"],"Different desktop exports")
                        continue
                    saved=json.loads(raw)
                    require(saved["body"]["study"]["request"]==dict(window=window,scenario=scenario),"Wrong request")
                    cases[key]=dict(sha256=signature,**audit(saved))
    print(json.dumps(dict(cases=cases,copies=3*len(args.profiles),comparisons=sum(v["comparisons"] for v in cases.values()))))


if __name__=="__main__":
    main()
