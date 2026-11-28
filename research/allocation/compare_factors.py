"""Fixed-protocol factor validation on the same six-stock OOS calendar."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd
from threadpoolctl import threadpool_limits

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"apps"/"engine"))
from qresearch.factor_study import FactorConfig, factor_study
from qresearch.option_book import HedgeConfig, hedge_study


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    spec=json.loads((HERE/"protocol.json").read_text())
    if hashlib.sha256(args.prices.read_bytes()).hexdigest()!=spec["panel_sha256"]:
        raise ValueError("Reference panel fingerprint differs")
    cfg=FactorConfig()
    panel=pd.read_csv(args.prices,usecols=["date",*spec["universe"]])
    first=panel.index[panel.date==spec["first_test"]].item()
    offset=63+cfg.train_sessions+cfg.horizon+cfg.embargo+1
    frame=panel.iloc[first-offset:].loc[lambda f:f.date<=spec["last_test"]].reset_index(drop=True)
    with threadpool_limits(1):
        report=factor_study(cfg,dict(assets=spec["universe"],synthetic=False,currency="USD"),frame)["results"]
        hedges=hedge_study(HedgeConfig())["results"]
    tab=report.pop("Factor evaluation")
    output=dict(data_sha256=spec["panel_sha256"],assets=spec["universe"],config=cfg.model_dump(),
                first=tab["wealth"][1]["date"],last=tab["wealth"][-1]["date"],sessions=len(tab["wealth"])-1,
                account_results=report,decay=tab["decay"],redundancy=tab["redundancy"],
                synthetic_hedge_config=HedgeConfig().model_dump(),
                synthetic_hedges={k:v["metrics"] for k,v in hedges.items()})
    args.output.write_text(json.dumps(output,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(output["sessions"],"out-of-sample sessions")


if __name__=="__main__":
    main()
