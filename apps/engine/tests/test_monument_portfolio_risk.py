import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from monument.portfolio_risk import Request, evaluate, example

ENGINE = Path(__file__).resolve().parents[1]


def body(request=None):
    return evaluate(request or example())["body"]


def test_shared_cash_reserves_without_netting_positions_or_expected_gains():
    result = body()
    # Quotes: CE 290 and PE 318; both 65 units; 20 INR per entry/exit.
    assert result["entry_cash_required_inr"] == 608 * 65 + 40
    assert result["exit_fee_reserve_inr"] == 40
    assert result["uncommitted_cash_after_reserve_inr"] == 45_000 - (608 * 65 + 80)
    assert result["sleeves"]["TREND"]["debit_at_risk_inr"] == 290 * 65 + 40
    assert result["sleeves"]["DEFENSIVE"]["debit_at_risk_inr"] == 318 * 65 + 40
    req = example()
    inadequate = req.limits.model_copy(update={"available_cash_inr": 39_599.99})
    failed = body(req.model_copy(update={"limits": inadequate}))
    assert failed["blockers"] == ["cash_including_exit_fee_reserve"]
    assert failed["verdict"] == "BLOCKED"


def test_opposite_deltas_net_but_gross_limit_cannot_be_hedged_away():
    req = example()
    result = body(req)
    greeks = [x["greeks"] for x in result["positions"].values()]
    assert len(greeks) == 2 and greeks[0]["delta"] > 0 > greeks[1]["delta"]
    assert all(g["vega_pct"] > 0 and g["gamma"] > 0 for g in greeks)
    checks = result["checks"]
    assert checks["absolute_net_delta_units"]["observed"] == pytest.approx(
        abs(sum(g["delta"] for g in greeks)))
    assert checks["gross_delta_units"]["observed"] == pytest.approx(sum(abs(g["delta"]) for g in greeks))
    assert result["net_greeks"]["vega_pct"] == pytest.approx(sum(g["vega_pct"] for g in greeks))
    limits = req.limits.model_copy(update={"max_gross_delta_units": 55.})
    failed = body(req.model_copy(update={"limits": limits}))
    assert "gross_delta_units" in failed["blockers"]
    assert "absolute_net_delta_units" not in failed["blockers"]
    assert "joint_stress_loss_inr" not in failed["blockers"]
    assert 24900. < result["worst_scenario"]["spot"] < 25100.
    assert result["worst_scenario"]["iv_shock_absolute"] == -.05
    assert result["checks"]["joint_stress_loss_inr"]["observed"] >= 9733.92
    reduced = req.limits.model_copy(update={"max_stress_loss_inr": 9700.})
    assert body(req.model_copy(update={"limits": reduced}))["blockers"] == ["joint_stress_loss_inr"]


def test_coarse_spot_grid_cannot_skip_convex_loss_trough():
    req = example()
    limits = req.limits.model_copy(update={"max_stress_loss_inr": 1000.})
    dense = body(req.model_copy(update={"limits": limits}))
    copy = req.model_dump()
    copy["portfolio"]["spots"] = (24500., 26000.)
    copy["limits"] = limits.model_dump()
    sparse = body(Request.model_validate(copy))
    assert sparse["blockers"] == dense["blockers"] == ["joint_stress_loss_inr"]
    assert sparse["worst_scenario"]["spot"] == dense["worst_scenario"]["spot"]
    assert sparse["checks"]["joint_stress_loss_inr"] == dense["checks"]["joint_stress_loss_inr"]


def test_first_expiry_minimum_matches_exact_intrinsic_on_shared_strike():
    req = example().model_dump()
    portfolio = req["portfolio"]
    # Both long legs mature at the same strike in six hours. At that strike
    # the entire straddle premium and fee reserve is lost, even if it is not
    # one of the user's supplied grid points.
    for leg in portfolio["legs"]:
        leg["strike"] = 25000.
        leg["expiry"] = portfolio["horizon"]
    portfolio["spots"] = (24500., 25500.)
    result = body(Request.model_validate(req))
    assert result["worst_scenario"]["spot"] == 25000.
    assert result["worst_scenario"]["marked_pnl_after_fee_reserve_inr"] == -39_600.
    assert "joint_stress_loss_inr" in result["blockers"]
    assert result["checks"]["absolute_debit_at_risk"]["observed"] == 39_600.


def test_rejects_short_duplicates_and_one_sided_stress():
    import copy
    config = example().model_dump()
    variants = (
        (("portfolio", "legs", 0, "lots"), -1),
        (("sleeves", 1, "contracts"), config["sleeves"][0]["contracts"]),
        (("portfolio", "iv_shocks"), (0., .05)),
    )
    for parts, value in variants:
        broken = copy.deepcopy(config)
        slot = broken
        for part in parts[:-1]:
            slot = slot[part]
        slot[parts[-1]] = value
        with pytest.raises(ValidationError):
            Request.model_validate(broken)


@pytest.mark.parametrize("terminator", (b"", b"\n", b"\r\n"))
def test_cli_replay_and_rejects_mutated_report(tmp_path, terminator):
    cmd = [sys.executable, "-m", "monument.portfolio_risk"]
    raw = subprocess.check_output([*cmd, "--example"], cwd=ENGINE)
    evidence = tmp_path / "portfolio-risk.json"
    raw = raw.rstrip(b"\r\n") + terminator
    evidence.write_bytes(raw)
    doc = json.loads(raw)
    assert doc["body"]["signal"] == "NO SIGNAL" and doc["body"]["execution"] == "disabled"
    assert doc["body"]["scenario_count"] == 12
    verified = subprocess.check_output([*cmd, "--verify", str(evidence)], cwd=ENGINE)
    assert json.loads(verified)["id"] == doc["id"]
    evidence.write_bytes(raw.replace(b'"scenario_count":12', b'"scenario_count":11'))
    assert subprocess.run([*cmd, "--verify", str(evidence)], cwd=ENGINE,
                          capture_output=True).returncode == 2
