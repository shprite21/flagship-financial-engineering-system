from math import fsum
import json
import subprocess
import sys

import pytest

from qresearch import option_pnl_bridge as b


def test_interactions_are_exactly_shared():
    x=(0.,0.,0.,0.,0.)
    y=(2.,3.,0.,0.,0.)
    v,p0,p1=b.shapley(x,y,lambda t:t[0]*t[1]+t[0]+10.)
    assert (p0,p1)==(10.,18.)
    assert v==pytest.approx({"spot":5.,"remaining_years":3.,"iv":0.,"rate":0.,"dividend":0.})


def test_price_and_cash_bridge_independent_fixture():
    a=b.evaluate(b.example())["body"]
    assert a["units"]==65 and a["quote_side_gross_inr"]==715
    assert a["net_inr"]==675 and a["stressed_net_inr"]==668.5
    assert fsum(a["net_components_inr"].values())==pytest.approx(675)
    assert a["net_components_inr"]["entry_half_spread"]==-32.5
    assert a["net_components_inr"]["exit_half_spread"]==-65
    assert a["net_components_inr"]["fees"]==-40
    assert a["lambda_market_mid"]>0 and a["execution"]=="disabled"


def test_put_lambda_signed_and_invalid_clocks_fail():
    req=b.example()
    assert b.evaluate(req.model_copy(update={"side":"PE"}))["body"]["lambda_market_mid"]<0
    with pytest.raises(ValueError,match="increasing"):
        b.Request(**(req.model_dump()|{"expiry":req.exit.as_of}))
    with pytest.raises(ValueError,match="tick"):
        b.Request(**(req.model_dump()|{"exit":req.exit.model_dump()|{"bid":162.001}}))


@pytest.mark.parametrize("terminator", (b"", b"\n", b"\r\n"))
def test_cli_exact_verification_and_mutation_rejected(tmp_path, terminator):
    command=[sys.executable,"-B","-m","qresearch.option_pnl_bridge"]
    raw=subprocess.check_output([*command,"--example"])
    path=tmp_path/"evidence.json"
    raw = raw.rstrip(b"\r\n") + terminator
    path.write_bytes(raw)
    assert json.loads(subprocess.check_output([*command,"--verify",str(path)]))["id"]==json.loads(raw)["id"]
    path.write_bytes(raw.replace(b'"net_inr":675.0',b'"net_inr":675.1',1))
    assert subprocess.run([*command,"--verify",str(path)],capture_output=True).returncode==2
