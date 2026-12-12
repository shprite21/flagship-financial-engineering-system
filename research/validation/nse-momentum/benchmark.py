"""Measure local archive ingestion, decisions, risk calculation, registry lookup and ASGI reads."""
import argparse
from pathlib import Path
import json
import platform
from statistics import median
from time import perf_counter
import os

from capture import load
from fastapi.testclient import TestClient
from threadpoolctl import threadpool_limits
from evidence.storage import Store
from evidence.experiment_index import search
from paper.models import Bar, StrategySpec
from paper.strategies import targets
from qresearch.history import load_history
from qresearch.risk_simulation import RiskConfig, simulate_risk
from run import specification, HERE
import flagship_api


def measure(function):
    function()
    seconds=[]
    for _ in range(5):
        start=perf_counter()
        function()
        seconds.append(perf_counter()-start)
    return dict(seconds=seconds,median_seconds=median(seconds))


def bench(archive,study,store_root):
    bundle=load(archive)
    research=specification(json.loads((HERE/"protocol.json").read_bytes())).research
    summary=json.loads((study/"risk-summary.json").read_bytes())
    registry=Store(store_root/"evidence")
    history,frame=load_history(registry,summary["history_id"])
    risk_config=RiskConfig(history_id=summary["history_id"],horizon=20,paths=10000,
                           weights=summary["exposures"]["equal_weight_scenario"]["weights"])
    # Timing fixture only. Adjusted research prices must never enter the raw paper feed.
    bars={}
    for name in research.symbols:
        group=[]
        for day,row in bundle.ohlcv[name].loc[:summary["calibration_end"]].tail(253).iterrows():
            label=day.date().isoformat()
            group.append(Bar(symbol=name,start=label+"T03:45Z",end=label+"T10:00Z",received_at=label+"T10:01Z",
                session=label,open=row.Open,high=row.High,low=row.Low,close=row.Close,volume=row.Volume))
        bars[name]=group
    signal=StrategySpec(name=research.name,adapter="research",reference="timing fixture",parameters=research.model_dump())
    # Isolated process, no server listener, startup daemon or user credentials.
    os.environ["Q_ENGINE_TOKEN"]="benchmark-local-only"
    flagship_api._store=registry
    with registry.db() as conn:
        count=conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]
    with threadpool_limits(limits=1):
        client=TestClient(flagship_api.app,headers={"x-q-engine-token":"benchmark-local-only"})
        try:
            def read_catalog():
                response=client.get("/api/evidence/catalog")
                response.raise_for_status()
                assert "quant" in response.json()
            timings=dict(
                frozen_source_ingestion=measure(lambda:load(archive)),
                paper_strategy_decision=measure(lambda:targets(signal,bars,[],{"positions":{}})),
                four_scenario_simulation=measure(lambda:simulate_risk(risk_config,history,frame)),
                registry_experiment_search=measure(lambda:search(registry,"dated-allocation","completed","inconclusive",0,15)),
                asgi_catalog=measure(read_catalog))
        finally:
            client.close()
    return dict(machine=platform.processor(),python=platform.python_version(),system=platform.system(),
        timing="One untimed warmup then five single-process observations per task. BLAS limited to one thread; concurrent machine load possible.",
        sizes=dict(ingest_sessions=len(bundle.benchmark),ingest_series=len(bundle.ohlcv)+1,decision_assets=len(bars),
                   decision_bars_per_asset=253,paths_per_scenario=10000,scenarios=4,horizon=20,registry_artifacts=count),
        limitations="Local-file ingest excludes external network. Paper strategy timing uses a research-price fixture. ASGI excludes TCP, gateway and browser.",
        measurements=timings)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("archive","study","store"):
        parser.add_argument("--"+name,type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(bench(args.archive,args.study,args.store),indent=2))
