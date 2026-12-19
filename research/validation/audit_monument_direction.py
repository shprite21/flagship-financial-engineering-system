"""Independent reader of the fictional direction panels. No engine imports or calls."""
import argparse
from datetime import timedelta
from hashlib import sha256
import json
from math import ceil, erfc, exp, floor, log, sqrt
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import erfinv

from audit_monument_variance import CLOCK, NAMES, WEIGHTS, Checks, digest, interval, require, stamp

DESIGN = "875d1cc7afcab7ee629b404e201bfa1b64f97dce4e9f163140692022074eff42"
FEATURES = "gap intraday range five basis iv pcr breadth activity stock_basis stock_iv wide_five wide_breadth".split()
TRIALS = {f"M{i}":list(range(n)) for i,n in enumerate((4,5,7,9,10,11,13))}
TRIALS.update(IO=[0,1,2,3,5,6],no_future=[0,1,2,3,5,6,7,8,9,10],
              no_option=[0,1,2,3,4,7,8,9,10],no_equity=[0,1,2,3,4,5,6,9,10],no_stock_future=[*range(9),10])
MODELS = ["zero","frequency","mean","momentum","historical","ewma","iv",*TRIALS]


def inputs(body,late,check):
    days = body["panels"]
    require(len(days)==320 and body["members"]==NAMES and
            stamp(body["known_from"])<stamp(body["effective_from"])<CLOCK[0] and
            stamp(body["effective_until"])>CLOCK[319],"Membership")
    check(body["weights"],WEIGHTS)
    last = np.full(50,100.)
    previous = 25000.
    features, changes, wide = [], [], []
    for i,d in enumerate(days):
        require(d["number"]==i+1 and stamp(d["end"])==CLOCK[i] and stamp(d["expiry"])==CLOCK[i+1] and
                stamp(d["event"])==CLOCK[i]-timedelta(seconds=1) and
                stamp(d["event"])<=stamp(d["received"])<=CLOCK[i] and d["previous"]==previous,"Clock")
        members = d["stocks"]
        require(len(members)==50 and all(r["low"]<=min(r["opening"],r["close"])<=max(r["opening"],r["close"])<=r["high"]
                                         for r in [*members,d]),"OHLC")
        for field,n in [("future",13),("call",8)]:
            require([j for j,r in enumerate(members) if r[field] is None]==([0] if late and (i+1)%n==0 else []),"Coverage")
        prices,volume,futures,calls = [np.array([r[f] for r in members],float) for f in ("close","volume","future","call")]
        returns = (prices-last)/last
        check(d["close"]/previous-1,np.sum(returns*WEIGHTS))
        require(min(volume)>0 and d["ce_oi"]>0 and d["pe_oi"]>=0,"Activity")
        changes.append(log(d["close"])-log(previous))
        width = log(d["high"])-log(d["low"])
        wide.append(bool(i>=20 and width>np.median([f[2] for f in features[-20:]])))
        breadth = np.sum(np.sign(returns)*WEIGHTS)
        activity = np.average(np.sign(returns),weights=volume)
        five = sum(changes[-5:])
        features.append([log(d["opening"]/previous),log(d["close"]/d["opening"]),width,five,
                         (d["future"]-d["close"])/d["close"],sqrt(8)*erfinv(d["call"]),d["pe_oi"]/d["ce_oi"],
                         breadth,activity,np.sum((futures-prices)/prices*WEIGHTS),
                         sqrt(8)*np.sum(erfinv(calls)*WEIGHTS),wide[-1]*five,wide[-1]*breadth])
        last,previous = prices,d["close"]
    categories = [0 if d["close"]<.998*d["previous"] else 2 if d["close"]>1.002*d["previous"] else 1 for d in days]
    return np.array(features), np.array(changes), np.array(wide), np.array(categories)


def fit(x,y):
    # Quasi-Newton on the likelihood in probability space. Check the score equation separately.
    weights = np.full((3,x.shape[1]),8.)
    weights[:,0] = 1
    target = np.eye(3)[y]

    def gradient(vector):
        w = vector.reshape(weights.shape)
        unscaled = np.exp(x@w.T)
        p = unscaled/unscaled.sum(axis=1,keepdims=True)
        objective = -(target*np.log(p)).sum()+(weights*w*w).sum()/2
        return objective, ((p-target).T@x+w*weights).ravel()

    outcome = minimize(gradient,np.zeros(weights.size),jac=True,method="BFGS",options={"gtol":1e-9})
    require(np.max(abs(gradient(outcome.x)[1]))<1e-5,"Independent fit did not converge")
    return outcome.x.reshape(weights.shape).T


def formation(t, start, end, features, labels, check):
    require((t["first"],t["last"],stamp(t["through"]))==(start+1,end,CLOCK[end-1]),"Training chronology")
    targets = labels[start+22:end]
    check(t["frequency"],np.eye(3)[targets].mean(axis=0))
    estimates = []
    for (name,idx),item in zip(TRIALS.items(),t["fits"],strict=True):
        raw = features[start+21:end-1,idx]
        valid = np.isfinite(raw).all(axis=1)
        x,y = raw[valid],targets[valid]
        require(item["columns"]==[FEATURES[j] for j in idx] and item["model"]==name and item["samples"]==len(x)
                and item["reason"] is None and len(x)>=60 and len(set(y))==3,"Model inputs")
        mu,scale = x.mean(axis=0),x.std(axis=0)
        check(item["means"],mu)
        check(item["scales"],scale)
        matrix = np.corrcoef(x.T)
        a,b = np.unravel_index(np.argmax(np.triu(abs(matrix),1)),matrix.shape)
        require(item["strongest_pair"]==[FEATURES[idx[a]],FEATURES[idx[b]]],"Redundancy")
        check(item["correlation"],matrix[a,b])
        design = np.column_stack([np.ones(len(x)),(x-mu)/scale])
        beta = fit(design,y)
        check(item["coefficients"],beta,"fit")
        estimates.append((idx,mu,scale,beta))
    return estimates,np.eye(3)[targets].mean(axis=0)


def cdf(x):
    return .5*erfc(-x/sqrt(2))


def controls(moves, frequency, iv):
    sd = np.linalg.norm(moves)/sqrt(22)
    weights = [.94**17/5]*5+[.06*.94**j for j in range(16,-1,-1)]
    ewma = sqrt(np.dot(weights,moves**2))
    yield np.array([0.,1.,0.])
    yield frequency
    for mu,sigma in [(moves.mean(),sd),(moves[-5:].mean(),sd),(0,sd),(0,ewma),(0,iv)]:
        a,b = [cdf((log(v)-mu)/sigma) for v in (.998,1.002)]
        yield np.array([a,b-a,1-b])


def valuation(m, spot, strike, iv, close, check):
    """Independent put-call parity, rounding and capacity calculation."""
    sigma = iv*sqrt(.8)
    z = log(spot/strike)/sigma+sigma/2
    call = spot*cdf(z)-strike*cdf(z-sigma)
    values = {}
    for side,price,item in zip(["CE","PE"],[call, call-spot+strike],m["options"],strict=True):
        check(item["fair"],price)
        asks = [5*ceil(price*(100+i)/5) for i in (1,2,3)]
        payout = floor(.5+5000*max(0,(close-strike)*(1 if side=="CE" else -1)))
        reason = "depth" if m["depth"]<50 else "budget" if asks[2]*50+6000>10000000 else None
        gross = payout-floor(price*5000+.5)
        net = [payout-cost*50-2000*k for k,cost in enumerate(asks,1)]
        require(item["side"]==side and item["ask_paise"]==asks and item["intrinsic_paise"]==payout and
                item["reason"]==reason and item["gross_paise"]==(0 if reason else gross) and
                item["net_paise"]==([0]*3 if reason else net),"Option value")
        values[side] = None if reason else np.array([gross,*net])
    return values


def evaluate(body, check):
    s = body["study"]
    x,changes,wide,labels = inputs(body,s["request"]["scenario"]=="late",check)
    require(len(s["matches"])==160 and len(s["training"])==8,"Incorrect split")
    scores = np.full((160,len(MODELS)),np.nan)
    probabilities = np.full((*scores.shape,3),np.nan)
    amounts = np.zeros((*scores.shape,4),int)
    excluded = np.zeros(scores.shape,bool)
    selected = np.zeros(scores.shape,bool)
    prefix = digest(["direction-input-v1",s["request"]])
    for i,d in enumerate(body["panels"][:-1]):
        prefix = digest([prefix,d])
        if i<159:
            continue
        t = i-159
        m = s["matches"][t]
        p = m["issue"]
        r = p["origin"]
        target = body["panels"][i+1]
        if t%20==0:
            training = s["training"][t//20]
            start = t if s["request"]["window"]=="rolling" else 0
            models,frequency = formation(training,start,i+1,x,labels,check)
        require(digest(dict(kind="monument_direction_issue_v1",body=p))==m["id"] and p["inputs"]==prefix and
                p["training"]==digest(training) and p["protocol"]==s["protocol"] and p["source"]==s["source"] and
                r["number"]==i+1 and r["end"]==d["end"] and r["close"]==d["close"] and
                r["outcome"]==labels[i] and r["wide"]==wide[i] and p["due"]==target["end"] and
                m["opening"]==target["opening"] and m["close"]==target["close"] and
                stamp(m["opening_time"])==CLOCK[i+1]-timedelta(minutes=375) and
                m["actual"]==labels[i+1] and m["split"]==("validation" if t<80 else "reserved") and
                m["depth"]==(25 if (i+2)%17==0 else 100),"Issue or target")
        check(r["change"],changes[i])
        for name,value in zip(FEATURES,x[i],strict=True):
            check(r["fields"][name],value if np.isfinite(value) else None)
        options = valuation(m,target["opening"],d["close"],x[i,5],target["close"],check)
        estimates = [(v,[]) for v in controls(changes[i-21:i+1],frequency,x[i,5])]
        for idx,mu,scale,beta in models:
            if not np.isfinite(x[i,idx]).all():
                estimates.append((None,[]))
            else:
                z = np.r_[1.,(x[i,idx]-mu)/scale]
                weights = np.exp(z@beta)
                estimates.append((weights/weights.sum(),z@(beta[:,2]-beta[:,0])))
        for j,(name,(expected,odds),e,l) in enumerate(zip(MODELS,estimates,p["estimates"],m["losses"],strict=True)):
            require(name==e["model"]==l["model"],"Order")
            if expected is None:
                require(e["reason"]=="missing_feature" and e["probabilities"] is None and not e["terms"] and
                        l["brier"] is None and l["side"] is None,"Uncovered model")
                continue
            require(e["reason"] is None and abs(sum(e["probabilities"])-1)<1e-12,"Probability mass")
            check(e["probabilities"],expected,"fit")
            if j>=7:
                beta = models[j-7][3]
                idx,mu,scale,_ = models[j-7]
                check(e["terms"],np.r_[1.,(x[i,idx]-mu)/scale]*(beta[:,2]-beta[:,0]),"loss")
                check(sum(e["terms"]),odds,"loss")
            probabilities[t,j] = expected
            scores[t,j] = expected@expected+1-2*expected[labels[i+1]]
            check(l["brier"],scores[t,j],"fit")
            a,_,b = expected
            side = "CE" if b>=.5 and b-a>=.1 else "PE" if a>=.5 and a-b>=.1 else None
            require(l["side"]==side,"Abstention")
            if side:
                selected[t,j] = True
                if options[side] is None:
                    excluded[t,j] = True
                else:
                    amounts[t,j] = options[side]
        require(m["common"]==np.isfinite(scores[t]).all(),"Unmatched date")
    return scores,probabilities,wide[159:-1],labels[160:],amounts,selected,excluded


def paired(info, scores, j, check):
    values = scores[:,j]-scores[:,7]
    idx = np.flatnonzero(np.isfinite(values))
    x = values[idx]
    n = len(x)
    check(info["delta"],x.mean() if n else None,"loss")
    require(info["count"]==n,"Pairs")
    reason = ("benchmark" if j==7 else "short_sample" if n<60 else
              "nonconsecutive" if np.any(np.diff(idx)>1) else "no_variation" if x.std()<1e-12 else None)
    require(info["reason"]==reason,"Inference eligibility")
    if reason:
        require(all(info[k] is None for k in ("hac","block5","block10","adjusted","p_value")),"Unsupported interval")
        return
    z = x-x.mean()
    kernel = np.maximum(0,1-np.abs(idx[:,None]-idx)/6)
    se = sqrt(z@kernel@z)/n
    probability = erfc(abs(x.mean())/se/sqrt(2))
    check(info["hac"],x.mean()+np.array([-1,1])*1.959963984540054*se,"loss")
    check(info["p_value"],probability,"loss")
    check(info["adjusted"],min(1.,probability*144*sum(1/i for i in range(1,145))),"loss")
    for k in [5,10]:
        check(info["block"+str(k)],interval(x,k),"loss")


def audit(saved):
    body = saved["body"]
    study = body["study"]
    require(saved["id"]==digest(dict(kind="monument_direction_study_v1",body=body)) and
            digest(body["design"])==DESIGN and study["protocol"]==digest(dict(
                kind="monument_direction_protocol_v1",body=body["design"])) and
            (study["classification"],study["signal"],study["execution"],study["version"])==
            ("synthetic-direction","NO SIGNAL","disabled",1),"Direction identity")
    tests = Checks()
    check = tests.close
    losses,probs,wide,labels,amounts,selected,excluded = evaluate(body, check)
    counts = []
    for i,(split,s) in enumerate(zip(("validation","reserved"),study["summary"],strict=True)):
        ids = np.arange(i*80,(i+1)*80)
        common = ids[np.isfinite(losses[ids]).all(axis=1)]
        counts.append(len(common))
        require(s["split"]==split and s["common"]==len(common) and s["wide"]==wide[common].sum(),"Common")
        check(s["observed"],np.eye(3)[labels[common]].mean(axis=0))
        for j,(name,a) in enumerate(zip(MODELS,s["scores"],strict=True)):
            eligible = ids[np.isfinite(losses[ids,j])]
            require(a["eligible"]==len(eligible) and a["model"]==name,"Eligible model")
            check(a["available"],losses[eligible,j].mean(),"loss")
            check(a["brier"],losses[common,j].mean(),"loss")
            check(a["forecast"],probs[common,j].mean(axis=0),"fit")
            for field,mask in [("wide",wide[common]),("narrow",~wide[common]),
                               ("first",common<ids[40]),("second",common>=ids[40])]:
                check(a[field],losses[common[mask],j].mean() if mask.any() else None,"loss")
            bins = np.digitize(probs[common,j,2],[1/3,2/3])
            for k,group in zip(range(3),a["calibration"],strict=True):
                sample = common[bins==k]
                require(group["count"]==len(sample),"Bin count")
                check(group["predicted"],probs[sample,j,2].mean() if len(sample) else None,"fit")
                check(group["observed"],(labels[sample]==2).mean() if len(sample) else None)
            decisions = selected[common,j].sum()
            skipped = excluded[common,j].sum()
            require((a["abstained"],a["excluded"],a["cases"])==(len(common)-decisions,skipped,decisions-skipped)
                    and [a["gross_paise"],*a["net_paise"]]==amounts[common,j].sum(axis=0).tolist(),"Cost stress")
            paired(a["paired"],losses[ids],j,check)
    return dict(id=saved["id"],common=counts,comparisons=tests.count,max_abs=tests.worst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles",type=Path,nargs="+")
    profiles = parser.parse_args().profiles
    cases = {}
    for window in ("rolling","expanding"):
        for scenario in ("complete","late"):
            suffix = window+"-"+scenario
            for profile in profiles:
                for width in (1440,1920,1366):
                    raw = (profile/f"{width}-direction-{suffix}.json").read_bytes()
                    signature = sha256(raw).hexdigest()
                    if suffix in cases:
                        require(cases[suffix]["sha256"]==signature,"Different browser exports")
                    else:
                        doc = json.loads(raw)
                        require(doc["body"]["study"]["request"]==dict(window=window,scenario=scenario),"Selection")
                        cases[suffix] = dict(sha256=signature,**audit(doc))
    print(json.dumps(dict(cases=cases,copies=3*len(profiles),comparisons=sum(x["comparisons"] for x in cases.values()))))


if __name__=="__main__":
    main()
