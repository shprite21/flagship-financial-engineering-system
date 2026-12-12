"""Compare the final development targets with an explicitly hypothetical equal-weight portfolio."""
import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
from capture import load
from evidence.storage import Store, atomic_json, digest
from qresearch.history import package
from qresearch.risk_simulation import RiskConfig
from qresearch.service import run


def stress(archive, study, store_root):
    project = json.loads((study/"result.json").read_bytes())
    bundle = load(archive)
    principal, horizon, paths = 100_000, 20, 10_000
    with ZipFile(study/"research-project.zip") as saved:
        manifest = json.loads(saved.read("manifest.json"))
        name = "experiments/"+project["trial_id"]+"/targets.csv"
        data = saved.read(name)
        if manifest["project_id"]!=project["project_id"] or digest(data)!=manifest["files"][name]:
            raise ValueError("Project or frozen target identity mismatch")
    targets=pd.read_csv(io.BytesIO(data),index_col=0,parse_dates=True,float_precision="round_trip")
    end=pd.Timestamp(project["partition"]["development_end"])
    symbols=list(bundle.ohlcv)
    if targets.index[-1]!=end or set(targets.columns)!=set(symbols):
        raise ValueError("Frozen target date or universe differs from the development account")
    prices=bundle.close().loc[:end,symbols].tail(253).copy()
    if len(prices)!=253:
        raise ValueError("Require 252 completed return observations for this scenario")
    prices.insert(0,"date",prices.index.strftime("%Y-%m-%d"))
    history=package("NSE momentum risk calibration through "+str(end.date()),prices,symbols,"INR",
        dict(kind="NSE fixed historical cohort",synthetic=False,metadata=bundle.metadata,project_id=project["project_id"],
             target_sha256=digest(data)),["Retrospective adjusted marks and a fixed cohort. Gaussian shocks and static exposures."])
    db=Store(store_root/"evidence")
    history_id=db.put("quant_dataset",history)
    summary=dict(history_id=history_id,calibration_end=str(end.date()),calibration_returns=252,paths=paths,
                 horizon_sessions=horizon,capital_inr=principal,confidence=.95,seed=42,exposures={})
    exposures={"frozen_target":targets.loc[end,symbols].to_dict(),"equal_weight_scenario":{s:1/len(symbols) for s in symbols}}
    for label,weights in exposures.items():
        config=RiskConfig(history_id=history_id,weights=weights,paths=paths,horizon=horizon,initial_value=principal)
        result_id=run(db,"multi-asset-risk",config,lambda:False,lambda *_:None)
        record=db.get(result_id,"quant_result")
        measurements=[]
        for row in record["results"]["Stress comparison"]["summary"]:
            scenario=row["scenario"]
            outcomes=record["results"][scenario]["outcomes"]
            loss=sorted(principal-r["terminal_value"] for r in outcomes)
            if len(loss)!=paths:
                raise ValueError("Incomplete simulated path population")
            # Linear interpolation at 95% of 9,999 and the exact worst 500 of 10,000.
            var=loss[9499] + .05*(loss[9500]-loss[9499])
            es=sum(loss[-500:])/500
            if not np.allclose([var,es],[row["var_loss"],row["expected_shortfall_loss"]],rtol=1e-12,atol=1e-8):
                raise ValueError("Independent loss-order check differs")
            measurements.append(dict(scenario=scenario,var_loss_inr=var,expected_shortfall_inr=es))
        atomic_json(study/(label+"-risk.json"),record)
        summary["exposures"][label]=dict(result_id=result_id,weights=weights,scenarios=measurements)
    atomic_json(study/"risk-summary.json",summary)
    print(json.dumps(summary,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--study",type=Path,required=True)
    parser.add_argument("--store",type=Path,required=True)
    args=parser.parse_args()
    stress(args.archive,args.study,args.store)
