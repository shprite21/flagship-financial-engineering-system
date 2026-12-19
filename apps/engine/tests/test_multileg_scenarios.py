import json
import subprocess
import sys

import pytest

from qresearch import multileg_scenarios as m
from qresearch.index_options import european


def test_ratio_exact_clear_bounds_and_execution_disabled():
    body=m.evaluate(m.example("ratio"))["body"]
    payoff=body["terminal_payoff"]
    assert body["signed_units"]==[65,-130]
    assert body["net_entry_cash_inr"]==1260
    assert payoff["unbounded_loss"] and not payoff["unbounded_gain"]
    assert payoff["minimum_pnl_inr"] is None and payoff["max_loss_inr"] is None
    assert payoff["maximum_pnl_inr"]==7760 and payoff["upper_spot_slope"]==-65
    assert payoff["breakeven_points"]==pytest.approx([25219.384615384617])
    assert body["execution"]=="disabled" and body["signal"]=="NO SIGNAL"
    assert body["short_legs"]


def test_calendar_settles_near_and_reprices_survivor():
    req=m.example("calendar")
    body=m.evaluate(req)["body"]
    assert body["terminal_payoff"] is None
    assert body["net_entry_cash_inr"]==-6605
    rows=[r for r in body["scenarios"] if r["spot"]==25100.]
    assert [x["legs"][0]["value_inr"] for x in rows]==[-6500.]*3
    assert all(x["legs"][0]["source"]=="intrinsic" and x["legs"][1]["source"]=="theoretical-survivor" for x in rows)
    vols=[r["legs"][1]["unit_value"] for r in rows]
    assert vols[0]<vols[1]<vols[2]
    expected=european(25100.,25000.,21/365,.06,.2,"CE",dividend=.01).price
    assert rows[1]["marked_pnl_inr"]==pytest.approx(-6605-6500+65*expected)


def test_crossed_and_duplicates_fail():
    req=m.example("ratio")
    with pytest.raises(ValueError,match="uncrossed"):
        m.Leg(**(req.legs[0].model_dump()|{"bid":101.}))
    with pytest.raises(ValueError,match="duplicate"):
        m.Request(**(req.model_dump()|{"legs":(req.legs[0],)*2}))
    with pytest.raises(ValueError,match="Horizon"):
        m.Request(**(req.model_dump()|{"horizon":req.horizon+m.timedelta(days=1)}))


@pytest.mark.parametrize("terminator", (b"", b"\n", b"\r\n"))
def test_content_verified_cli(tmp_path, terminator):
    cmd=[sys.executable,"-B","-m","qresearch.multileg_scenarios"]
    path=tmp_path/"scenario.json"
    raw=subprocess.check_output([*cmd,"--example","calendar"])
    raw = raw.rstrip(b"\r\n") + terminator
    path.write_bytes(raw)
    verified=json.loads(subprocess.check_output([*cmd,"--verify",str(path)]))
    assert verified==dict(id=json.loads(raw)["id"],verified=True,execution="disabled")
    path.write_bytes(raw.replace(b'"marked_pnl_inr":',b'"unverified":',1))
    assert subprocess.run([*cmd,"--verify",str(path)],capture_output=True).returncode==2
