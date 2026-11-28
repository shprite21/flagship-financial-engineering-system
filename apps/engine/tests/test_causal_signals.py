import json

import numpy as np
import pandas as pd
import pytest

from evidence.storage import Store
from qresearch.causal_signals import KalmanConfig, MacroAllocationConfig, kalman_compare, local_level_step
from qresearch.history import package
from qresearch.macro import FRED, MacroConfig, _sha
from qresearch.replay import replay
from qresearch.service import run


def test_local_level_forecasts_use_previous_observation():
    assert local_level_step(1.,.3,.2,.5,2.)==pytest.approx((1.5,.25,1.,1.))
    frame=pd.DataFrame({"date":pd.bdate_range("2020-01-01",periods=110).strftime("%Y-%m-%d"),
                        "A":np.exp(np.random.default_rng(91).normal(0,.01,110).cumsum())})
    config=KalmanConfig(evaluation=30)
    history={"assets":["A"],"synthetic":True}
    def rows():
        return kalman_compare(config,history,frame)["results"]["Forecasts"]["observations"]
    first=rows()
    frame.loc[80,"A"]*=1.5
    result=rows()
    assert first[0]["kalman"]==result[0]["kalman"]
    assert first[0]["information_through"]<first[0]["date"]
    assert first[1]["kalman"]!=result[1]["kalman"]


def test_vintage_eligibility_next_close_and_offline_replay(tmp_path):
    db=Store(tmp_path/"store")
    dates=pd.bdate_range("2020-02-03",periods=50).strftime("%Y-%m-%d")
    data=pd.DataFrame(dict(date=dates,A=np.full(50,100.),B=np.full(50,50.)))
    history=db.put("quant_dataset",package("Synthetic levels",data,["A","B"],"USD",{"synthetic":True},[]))
    config=MacroConfig(provider="fred",start="2019-12-01",end="2020-02-29")
    payload=dict(count=3,offset=0,limit=1000,observations=[
        dict(date="2019-12-01",realtime_start="2020-01-02",realtime_end="9999-12-31",value="10"),
        dict(date="2020-01-01",realtime_start="2020-02-01",realtime_end="2020-03-02",value="9"),
        dict(date="2020-01-01",realtime_start="2020-03-03",realtime_end="9999-12-31",value="11")])
    raw=json.dumps(payload)
    source=dict(schema=1,request=config.identity(),endpoint=FRED,captured_utc="2021-01-01T00:00:00Z",
                pages=[dict(utf8=raw,sha256=_sha(raw))])
    vintage=db.put("quant_result",dict(action="macro-vintages",source=source))
    key=run(db,"macro-allocation",MacroAllocationConfig(history_id=history,macro_result_id=vintage),
            lambda:False,lambda *_:None)
    result=db.get(key,"quant_result")
    rows=result["results"]["Macro rule"]["decisions"]
    changed=next(row for row in rows if row["risky_weight"]==.4)
    assert changed["latest_vintage"]=="2020-03-03" and changed["date"]=="2020-03-05"
    f=tmp_path/"result.json"
    f.write_text(json.dumps(result),encoding="utf-8")
    assert replay(f)["exact"]
