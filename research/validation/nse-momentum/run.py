"""Run the frozen NSE cohort through FES research projects and Strategy Survival."""
import argparse
import json
from pathlib import Path

from capture import HERE, load
from apps.research_api import Decision, ResearchWorkspace
from evidence.storage import atomic_json, digest
from research.projects.models import Specification, DatasetRequest, TrialRequest
from research.projects.service import DATA_KEYS, ProjectService, encode_bundle
from research.projects.report import export
from research.survival.service import SurvivalService
from scripts.single_strategy_example import wait_for


def specification(p):
    h=p["hypothesis"]
    return Specification.model_validate(dict(market="IN",holdout_fraction=p["holdout_fraction"],
        thesis=dict(title=p["name"],research_question="Does NSE own-price momentum survive costs and chronological evaluation?",
            economic_hypothesis=h, mechanism="Delayed adjustment to information may produce persistent price trends.",
            holding_period="Daily target review, variable holding duration",alpha_source="Trailing own-price momentum",
            failure_conditions="Reversals, execution costs or excessive drawdown erase net performance.",
            acceptance_criteria=p["evaluation"],rejection_criteria="Reject promotion on failed mandate or integrity gates.",
            limitations=p["historical_alternative"]),
        signal_notes=p["execution"],portfolio_notes=p["selection"],
        research=dict(name=p["name"],hypothesis=h, data_mode="yahoo",period="5y",symbols=list(p["selection_isins_as_of_formation"]),
            benchmark=p["benchmark"],sleeves=[dict(strategy=p["strategy"],lookback=p["lookback"],budget=100)],
            initial_capital=p["initial_capital_inr"], long_only=True,regime_enabled=False,rebalance=p["rebalance"],
            portfolio_method=p["sizing"],portfolio_lookback=p["portfolio_lookback"],volatility_target=p["volatility_target"],
            max_asset_weight=p["max_asset_weight"],max_gross_exposure=p["max_gross"],max_net_exposure=p["max_gross"],
            drawdown_limit=p["max_drawdown"],commission_bps=p["commission_bps"],slippage_bps=p["slippage_bps"],
            train_window=p["train_sessions"],test_window=p["test_sessions"],min_oos_sharpe=.5)))


def wait_task(projects, key):
    def terminal():
        fail=projects._last(key,"failed")
        if fail:
            raise RuntimeError(fail["error"])
        return projects._last(key,"completed")
    return wait_for(terminal,timeout=600)


def run(archive, store_root, output):
    p = json.loads((HERE/"protocol.json").read_bytes())
    spec = specification(p)
    bundle = load(archive)
    output.mkdir(parents=True,exist_ok=True)
    receipt = output/"study.json"
    state = json.loads(receipt.read_bytes()) if receipt.exists() else {}
    def retain(**values):
        state.update(values)
        atomic_json(receipt,state)
    source_id = digest(dict(protocol=p,market=bundle.metadata["source_hashes"],exchange=bundle.metadata["benchmark_exchange_receipts"]))
    if state and (state["source_id"] != source_id or state["store_root"] != str(store_root.resolve())):
        raise ValueError("Existing study belongs to another source or store")
    workspace = ResearchWorkspace(store_root/"experiments")
    survival = SurvivalService(workspace)
    projects = ProjectService(workspace,survival)
    try:
        if "project_id" not in state:
            project=projects.create(spec)
            retain(project_id=project["id"],revision_id=project["revision_id"],source_id=source_id,
                   store_root=str(store_root.resolve()))
        key=state["project_id"]
        if "dataset_task" not in state:
            mandate=spec.research.model_dump()
            archive_id=projects.store.put("observed_project_input",dict(snapshot=encode_bundle(bundle),
                request={k:v for k,v in mandate.items() if k in DATA_KEYS},protocol=p))
            task=projects.capture(key,DatasetRequest(observed_snapshot_id=archive_id,reason="Freeze observed NSE cohort before the development trial."))
            retain(archive_id=archive_id,dataset_task=task["id"])
        data=wait_task(projects,state["dataset_task"])
        if "trial_id" not in state:
            ids=projects.trials(key,TrialRequest(revision_id=state["revision_id"],dataset_id=data["dataset_id"],
                reason="Run the predeclared 63-session momentum rule once."))
            retain(dataset_id=data["dataset_id"],trial_id=ids["trial_ids"][0])
        trial_id=state["trial_id"]
        wait_for(lambda: projects.trial(key,trial_id)["status"] in ("completed","failed"),timeout=600)
        trial=projects.trial(key,trial_id,inspect=True)
        if not trial["result"]:
            raise RuntimeError(trial["error"] or "Development trial has no completed evidence")
        if "validation_id" not in state:
            retain(validation_id=projects.validate(key,trial_id)["id"],run_id=trial["run_id"])
        wait_for(lambda: survival.get(state["validation_id"])["status"] in ("completed","failed"),timeout=900)
        validation=survival.get(state["validation_id"])
        if validation["status"]!="completed":
            raise RuntimeError(validation.get("error","Strategy Survival failed"))
        if "holdout_task" not in state:
            task=projects.reveal(key,trial_id,"Evaluate the originally declared rule once on the reserved final 20 percent.")
            retain(holdout_task=task["id"])
        held=projects.store.get(wait_task(projects,state["holdout_task"])["oos_id"],"project_oos")
        result=trial["result"]
        partition=projects.store.get(data["dataset_id"],"project_dataset")["partition"]
        gates=validation["result"]
        blocked=[g for g in result["gates"] if g["status"]=="blocked"]
        if blocked and not any(e["action"]=="experiment_decision_recorded" and e["body"]["trial_id"]==trial_id
                               for e in projects.store.events(key)):
            projects.decide(key,trial_id,Decision(status="rejected",rationale=
                "Automated application of the original mandate. "+ " ".join(g["detail"] for g in blocked)))
        benchmark=bundle.benchmark["Close"]
        cut=partition["development_observations"]
        holdout_benchmark=float(benchmark.iloc[-1]/benchmark.iloc[cut-1]-1)
        summary=dict(study=p["name"],source_id=source_id,project_id=key,trial_id=trial_id,run_id=trial["run_id"],
            validation_id=state["validation_id"],dataset_sha256=data["dataset_hash"],symbols=len(bundle.ohlcv),
            observed_sessions=len(bundle.benchmark),partition=partition,development=result["metrics"],
            walk_forward=result["validation"]["metrics"],complete_walk_forward_windows=result["validation"]["complete_windows"],
            cost_stress=result["cost_stress"],mandate_gates=result["gates"],holdout=held["metrics"],
            holdout_benchmark_return=holdout_benchmark,survival_summary=gates["summary"],
            survival_layers=[{"layer":v.get("layer",v.get("id")),"status":v["status"]} for v in gates["layers"]],
            original_mandate_eligible=result["paper_candidate_eligible"],decision=workspace.get(trial["run_id"]).get("decision"),
            execution=p["execution"],
            prospective_observations=0,prospective_fills=0)
        (output/"research-project.zip").write_bytes(export(projects,key,packed=True))
        atomic_json(output/"result.json",summary)
        print(json.dumps(summary,indent=2,allow_nan=False))
    finally:
        workspace.executor.shutdown(wait=True)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--store",type=Path,required=True,help="Local FES data root with its engine stopped")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    run(args.archive,args.store,args.output)
