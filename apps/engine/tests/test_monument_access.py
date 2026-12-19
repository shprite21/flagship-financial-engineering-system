"""Offline source controls and portable fixture replay, including negative cases."""
import json
import subprocess
import sys
from hashlib import sha256
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

import flagship_api
from data.fyers_archive import load_archive
from data.fyers_chain import discovery, select_expiry
from data.synthetic_chain import STEPS, SyntheticChain
from evidence.storage import Store, canonical, digest
from monument.restore import Restore, restore, restore_file
from monument.snapshots import KIND, package, publish, read
from paper import api
from scripts import fyers_daily_feed as daily

ROOT = "/api/research/monument"


def test_no_credentials_transport_or_saved_data(monkeypatch, tmp_path):
    monkeypatch.setenv("FYERS_APP_ID", "fake")
    monkeypatch.setenv("FYERS_ACCESS_TOKEN", "private-test")
    monkeypatch.setattr(daily.requests, "get", lambda *a, **kw: pytest.fail("network"))
    monkeypatch.setattr(daily, "os", SimpleNamespace(environ=None))
    with pytest.raises(ValueError, match="section 11"):
        daily.HistoryClient()
    with pytest.raises(ValueError, match="section 11"):
        load_archive([], "", "2y", "0"*64, object())
    monkeypatch.setattr(sys, "argv", ["publisher", "--watch", "--reference", "absent", "--directory", str(tmp_path)])
    with pytest.raises(ValueError, match="section 11"):
        daily.main()
    assert not list(tmp_path.iterdir())


def test_restricted_callback_recovers_actionable_reason(monkeypatch):
    def rejected(*args, **kwargs):
        raise HTTPError("private", 409, "private", {}, None)
    monkeypatch.setenv("Q_MARKET_GATEWAY_URL", "http://127.0.0.1")
    monkeypatch.setattr(api, "urlopen", rejected)
    with pytest.raises(ValueError, match="section 11") as error:
        api.gateway_feed(SimpleNamespace(provider="fyers", market="IN", interval="1d", universe=["ABC.NS"]))
    assert "private" not in str(error.value)


def test_chain_uses_exact_advertised_identifiers_not_calendar_arithmetic():
    request = discovery(50)
    rows = [dict(date="30-12-2026", expiry=1798600001), dict(date="18-12-2026", expiry="1797520000")]
    assert request.timestamp == ""
    assert select_expiry(request, rows, "30-12-2026").timestamp == "1798600001"
    assert select_expiry(request, rows, "18-12-2026").timestamp == "1797520000"
    for bad in [[], rows[:1], rows*2, [*rows, dict(date="17-12-2026", expiry=1797520000)],
                [*rows, dict(date="18-12-2026", expiry="1797520001")],
                [*rows, dict(date="31-02-2026", expiry="1797520001")],
                [dict(date="18-12-2026", expiry=x) for x in (True, "", 1.5)]]:
        with pytest.raises(ValueError):
            select_expiry(request, bad, "18-12-2026")


def test_access_contract_and_refused_input(monkeypatch, tmp_path):
    db = Store(tmp_path)
    monkeypatch.setattr(flagship_api, "_store", db)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "local-fixture")
    client = TestClient(flagship_api.app)
    for path in ("/discovery", "/restore"):
        assert client.post(ROOT+path, json={}).status_code == 403
    client.headers["x-q-engine-token"] = "local-fixture"
    assert client.get(ROOT+"/profile").json()["fyers"] == "restricted"
    for count in (1, 10, 20, 50):
        data = client.post(ROOT+"/discovery", json=dict(cycle="monthly", strikes=count)).json()
        assert data["network_requests"] == 0 and data["observed_provider_legs"] is None
        assert data["nearest"]["timestamp"] == "" and data["expiry_date"] == "30-12-2026"
        assert data["requested_legs"] == 4*count+2 and data["fixture_legs"] == 42
        assert data["account"] == data["plan"] == "unverified"
    for change in [dict(strikes=v) for v in (0, 51, True, "1", 2.1)] + [dict(timestamp=""), dict(live=True)]:
        assert client.post(ROOT+"/discovery", json={"cycle":"monthly", "strikes":10, **change}).status_code == 422
    body = dict(provider="synthetic-v1", cycle="monthly", scenario="fresh", id="a"*64, file_sha256="0"*64)
    for change in (dict(provider="fyers"), dict(inputs={}), dict(file_sha256="bad")):
        assert client.post(ROOT+"/restore", json={**body, **change}).status_code == 422
    assert client.post(ROOT+"/restore", json=body).status_code == 409
    with db.db() as con:
        assert con.execute("SELECT count(*) FROM artifacts").fetchone()[0] == 0


@pytest.mark.parametrize("cycle", ["weekly", "monthly"])
def test_restore_every_scenario_across_profiles(tmp_path, cycle):
    source = Store(tmp_path/"source")
    target = Store(tmp_path/"destination")
    for scenario in STEPS:
        row = publish(source, SyntheticChain(), cycle, scenario)
        raw = canonical(package(source, row.id).model_dump(mode="json")).encode()
        command = Restore(id=row.id, provider="synthetic-v1", cycle=cycle, scenario=scenario,
                          file_sha256=sha256(raw).hexdigest())
        assert restore(target, command) == row
        assert restore(target, command) == row
        assert canonical(package(target, row.id).model_dump(mode="json")).encode() == raw
    with target.db() as con:
        assert con.execute("SELECT count(*) FROM artifacts WHERE kind=?", (KIND,)).fetchone()[0] == len(STEPS)


def test_rejects_rehashed_inputs_and_modified_bytes_before_writes(tmp_path):
    source = Store(tmp_path/"source")
    item = publish(source, SyntheticChain(), "weekly", "partial")
    doc = package(source, item.id).model_dump(mode="json")
    raw = canonical(doc).encode()
    target = Store(tmp_path/"destination")
    path = tmp_path/"fixture.json"
    doc["body"]["inputs"]["quotes"][0]["volume"] += 1
    doc["id"] = digest(dict(kind=KIND, body=doc["body"]))
    for bad in [raw+b"\n", canonical(doc).encode(), b"{}"," ".encode()*8_000_001]:
        path.write_bytes(bad)
        with pytest.raises(ValueError):
            restore_file(target, path)
    with target.db() as con:
        assert not con.execute("SELECT * FROM artifacts").fetchall()
    assert not list(target.root.rglob("*.parquet"))
    path.write_bytes(raw)
    output = subprocess.check_output([sys.executable, "-B", "-m", "monument.restore", str(path),
                                      "--root", str(tmp_path/"fresh")], timeout=45)
    assert json.loads(output)["id"] == item.id
    assert read(Store(tmp_path/"fresh"/"evidence"), item.id) == item
