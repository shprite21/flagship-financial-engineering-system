import json
from datetime import date, timedelta
from statistics import NormalDist

import numpy as np
import pandas as pd
import pytest

from evidence.storage import Store
from qresearch.causal_signals import MacroAllocationConfig, monthly_decision
from qresearch.history import ScenarioConfig, package
from qresearch.macro import FRED, MacroConfig, _sha
from qresearch.macro_example import MacroExampleConfig, macro_release_example
from qresearch.regimes import RegimeConfig
from qresearch.replay import replay
from qresearch.service import run


def save(db, action, config):
    return db.get(run(db, action, config, lambda: False, lambda *_: None), "quant_result")


def test_whole_window_with_missing_data_and_independent_cash_ledger(tmp_path):
    result = save(Store(tmp_path/"db"), "macro-release-example", MacroExampleConfig())
    rows = result["results"]["Macro rule"]["decisions"]
    prices = {r["date"]: r for r in result["source"]["rows"]}
    assert [r["date"] for r in rows] == list(prices)[:-1]
    assert sum(r["status"] == "eligible" for r in rows) == 47
    assert result["results"]["Sample coverage"]["metrics"]["fallback_bars"] == 28
    by_date = {r["date"]:r for r in rows}
    assert by_date["2024-02-27"]["change"] == -1
    assert by_date["2024-02-28"]["change"] == 3
    assert by_date["2024-02-28"]["first_numeric_vintage"] == "2024-02-12"
    assert by_date["2024-03-14"]["status"] == "missing_value"
    assert by_date["2024-05-15"]["status"] == "missing_calendar_month"
    for name in ("constant","macro"):
        cash = 100_000
        holdings = dict(SYNTH_A=0, SYNTH_B=0)
        trades = result["results"][name]["trades"]
        for i, row in enumerate(result["results"]["Macro rule"]["wealth"]):
            for leg in (leg for leg in trades if leg["date"] == row["date"]):
                assert i > 0 and leg["signal_date"] == rows[i-1]["date"]
                assert type(leg["quantity"]) is int
                if leg["accepted"]:
                    cash -= leg["quantity"]*leg["price"] + leg["commission"]
                    holdings[leg["asset"]] += leg["quantity"]
            assert cash >= 0
            assert cash+sum(qty*prices[row["date"]][a] for a,qty in holdings.items()) == pytest.approx(row[name],abs=1e-7,rel=0)
    file = tmp_path/"study.json"
    file.write_text(json.dumps(result))
    assert replay(file)["exact"]


def test_saved_fred_fixed_window_revisions_and_replay(tmp_path):
    db = Store(tmp_path/"db")
    fixture = macro_release_example(MacroExampleConfig())["source"]
    frame = pd.DataFrame(fixture["rows"])
    history_id = db.put("quant_dataset", package("Illustrative prices", frame, ["SYNTH_A","SYNTH_B"], "USD",
                                                {"synthetic":True}, []))
    meta = MacroConfig(provider="fred", series="TEST_INDEX", start="2023-11-01",end="2024-05-01")
    def study(revised):
        grouped = {}
        for source in fixture["releases"]:
            grouped.setdefault(source["period"], []).append(source)
        raw_rows = []
        for period, events in grouped.items():
            for i, event in enumerate(events):
                end = (date.fromisoformat(events[i+1]["published"])-timedelta(days=1)).isoformat() if i+1<len(events) else "9999-12-31"
                value = revised if event["published"]=="2024-02-26" else event["value"]
                raw_rows.append(dict(date=period,realtime_start=event["published"],realtime_end=end,value=value))
        raw = json.dumps(dict(observations=raw_rows,count=len(raw_rows),limit=1000,offset=0))
        frozen = dict(schema=1,request=meta.identity(),endpoint=FRED,captured_utc=fixture["captured_utc"],
                      pages=[dict(utf8=raw,sha256=_sha(raw))])
        macro_id = db.put("quant_result",dict(action="macro-vintages",source=frozen))
        return save(db,"macro-allocation",MacroAllocationConfig(history_id=history_id,macro_result_id=macro_id,
            evaluation_start="2024-02-01",evaluation_end="2024-05-15",max_release_age=45))
    original, altered = study(103), study(81)
    old, new = (r["results"]["Macro rule"] for r in (original,altered))
    assert [r for r in old["decisions"] if r["date"]<"2024-02-28"] == [r for r in new["decisions"] if r["date"]<"2024-02-28"]
    assert [r for r in old["wealth"] if r["date"]<"2024-02-29"] == [r for r in new["wealth"] if r["date"]<"2024-02-29"]
    assert old["decisions"] != new["decisions"]
    path=tmp_path/"fixed.json"
    path.write_text(json.dumps(original))
    assert replay(path)["exact"]


@pytest.mark.parametrize("config", [
    {"evaluation_start":"2024-02-02","evaluation_end":""},
    {"evaluation_start":"2024-03-01","evaluation_end":"2024-02-01"},
    {"evaluation_start":"not a date","evaluation_end":"2024-02-01"},
    {"evaluation_start":"2024-02-03"}, {"evaluation_end":"2024-05-16"},
])
def test_unusable_window_is_rejected(config):
    with pytest.raises(ValueError):
        macro_release_example(MacroExampleConfig(**config))


def test_stale_first_release_null_fallback_and_no_information():
    vins = {"2024-01-01":[("2024-02-01","9999-12-31",1.)],
            "2024-02-01":[("2024-03-01","2024-04-18",2.),("2024-04-19","9999-12-31",3.)]}
    row = monthly_decision("2024-04-23",sorted(vins,reverse=True),vins,45)
    assert row["status"] == "stale_observation" and row["change"] is None and row["release_age_days"] == 51
    assert monthly_decision("2024-01-02",sorted(vins),vins,45)["status"] == "insufficient_history"
    single = macro_release_example(MacroExampleConfig(evaluation_start="2024-03-14",evaluation_end="2024-03-14"))
    assert all(r["macro"]==r["constant"] for r in single["results"]["Macro rule"]["wealth"])
    with pytest.raises(InterruptedError):
        macro_release_example(MacroExampleConfig(),cancel=lambda:True)


def test_predicted_probabilities_brier_and_refit_alignment(tmp_path):
    db = Store(tmp_path/"db")
    key = run(db,"history-scenario",ScenarioConfig(assets=3,observations=340,seed=42),lambda:False,lambda *_:None)
    result = save(db,"hmm-multi-strategy",RegimeConfig(history_id=key,initial_train=200,refit_every=70,iterations=80))
    prices = result["inputs"]["history"]["results"]["History"]["observations"]
    levels = [np.mean(np.log([r[a] for a in result["inputs"]["history"]["assets"]])) for r in prices]
    origins = result["results"]["HMM allocation"]["regimes"]
    score = result["results"]["Next-session downside forecast"]
    assert len(score["observations"]) == len(origins)-1 == 140
    losses, base_losses = [], []
    for i,(origin, scored) in enumerate(zip(origins,score["observations"]), start=199):
        fit = result["fits"][origin["fit"]]
        labels = [fit["state_labels"][str(j)] for j in range(3)]
        current = [origin[s] for s in labels]
        prior = [sum(current[j]*fit["transition"][j][k] for j in range(3)) for k in range(3)]
        assert sum(prior) == pytest.approx(1.,abs=1e-12,rel=0)
        assert [origin["next_"+s] for s in labels] == pytest.approx(prior,abs=1e-12,rel=0)
        z = -fit["scaler_mean"][0]/fit["scaler_scale"][0]
        probability = sum(prior[j]*NormalDist(fit["means"][j][0],fit["covariances"][j][0][0]**.5).cdf(z) for j in range(3))
        assert scored["probability"] == pytest.approx(probability,abs=1e-12,rel=0)
        assert fit["last_date"] <= scored["origin_date"] == prices[i]["date"] < scored["date"] == prices[i+1]["date"]
        realized = int(levels[i+1] < levels[i])
        assert scored["negative_return"] == realized
        fit_end = next(j for j,r in enumerate(prices) if r["date"]==fit["last_date"])
        base = np.mean(np.diff(levels)[58:fit_end]<0)  # First complete 60-close feature row is index 59.
        assert scored["baseline_probability"] == pytest.approx(base)
        losses.append((probability-realized)**2)
        base_losses.append((base-realized)**2)
    assert score["metrics"]["hmm_brier"] == pytest.approx(np.mean(losses),abs=1e-12,rel=0)
    assert score["metrics"]["baseline_brier"] == pytest.approx(np.mean(base_losses),abs=1e-12,rel=0)


def test_forecasts_are_invariant_to_state_numbering(monkeypatch):
    from hmmlearn.hmm import GaussianHMM
    from qresearch.history import scenario
    from qresearch.service import ACTIONS

    history = scenario(ScenarioConfig(assets=3, observations=250, seed=42))
    frame = pd.DataFrame(history["results"]["History"]["observations"])
    config = RegimeConfig(initial_train=200, refit_every=70, iterations=80)
    model_action = ACTIONS["hmm-multi-strategy"][1]
    original = model_action(config, history, frame)["results"]
    fit = GaussianHMM.fit

    def fit_permuted(model, *args, **kwargs):
        fit(model, *args, **kwargs)
        permutation = [2, 0, 1]
        model.startprob_ = model.startprob_[permutation]
        model.transmat_ = model.transmat_[np.ix_(permutation, permutation)]
        model.means_ = model.means_[permutation]
        model.covars_ = model.covars_[permutation]
        return model

    monkeypatch.setattr(GaussianHMM, "fit", fit_permuted)
    permuted = model_action(config, history, frame)["results"]
    probabilities = ["trend", "range", "high_volatility"]
    for before, after in zip(original["HMM allocation"]["regimes"], permuted["HMM allocation"]["regimes"], strict=True):
        assert (before["date"], before["regime"]) == (after["date"], after["regime"])
        for field in probabilities + ["next_" + p for p in probabilities] + ["next_negative_probability"]:
            assert before[field] == pytest.approx(after[field], abs=1e-12, rel=0)
    assert original["Next-session downside forecast"]["metrics"]["hmm_brier"] == pytest.approx(
        permuted["Next-session downside forecast"]["metrics"]["hmm_brier"], abs=1e-12, rel=0)
