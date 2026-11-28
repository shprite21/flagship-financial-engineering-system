"""Provider-shaped controlled responses. No key, private dataset, or network required."""
import copy
import json

import pytest

from qresearch import macro


CAPTURED = "2025-08-02T18:00:00+00:00"


def fred_page(first="2.5", revised="3.1", missing="."):
    return dict(count=3, offset=0, limit=1000, observations=[
        dict(date="2020-01-01", realtime_start="2020-02-10", realtime_end="2020-05-14", value=first),
        dict(date="2020-01-01", realtime_start="2020-05-15", realtime_end="9999-12-31", value=revised),
        dict(date="2020-02-01", realtime_start="2020-03-10", realtime_end="9999-12-31", value=missing)])


def archive(config, payload):
    raw = json.dumps(payload)
    return dict(schema=1, request=config.identity(), captured_utc=CAPTURED,
                endpoint=macro.FRED if config.provider == "fred" else macro.WORLD_BANK+"/IND/indicator/FP.CPI.TOTL.ZG",
                pages=[dict(utf8=raw, sha256=macro._sha(raw))])


def view(config, frozen, decision):
    c = config.model_copy(update={"decision_utc":decision})
    return macro.macro_vintages(c, frozen_source=frozen)["results"]["Macro observations"]["observations"]


def test_fred_day_precision_and_revisions():
    c = macro.MacroConfig(provider="fred")
    s = archive(c, fred_page())
    assert view(c,s,"2020-02-11T05:59:59Z") == []  # Still Feb 10 in Chicago
    assert view(c,s,"2020-02-11T06:00:00Z") == [
        {"period":"2020-01-01","value":2.5,"vintage_start":"2020-02-10"}]
    prior = view(c,s,"2020-05-16T04:59:59Z")
    assert [r["value"] for r in prior] == [2.5,None]
    assert [r["value"] for r in view(c,s,"2020-05-16T05:00:00Z")] == [3.1,None]
    changed = fred_page(revised="900")
    changed["observations"][1]["realtime_start"] = "2020-06-01"
    changed["observations"][0]["realtime_end"] = "2020-05-31"
    assert view(c,archive(c,changed),"2020-05-16T04:59:59Z") == prior


def test_official_world_bank_shape_capture_and_offline_replay(monkeypatch):
    payload = [dict(page=1,pages=1,total=2,per_page=1000,lastupdated="2025-08-01"),
               [dict(date="2016",indicator={"id":"FP.CPI.TOTL.ZG"},countryiso3code="IND",value=None),
                dict(date="2015",indicator={"id":"FP.CPI.TOTL.ZG"},countryiso3code="IND",value=3.5)]]
    def capture(url, params, cancel, key):
        assert url == macro.WORLD_BANK+"/IND/indicator/FP.CPI.TOTL.ZG"
        assert params == {"date":"2015:2024","page":1,"format":"json","per_page":1000,"source":2}
        assert key == ""
        return json.dumps(payload)
    monkeypatch.setattr(macro,"_download",capture)
    c = macro.MacroConfig()
    result = macro.macro_vintages(c)
    source = result["source"]
    monkeypatch.setattr(macro,"_download",lambda *_: pytest.fail("Unexpected network access on replay"))
    assert macro.macro_vintages(c, frozen_source=source) == result
    assert [r["value"] for r in view(c,source,source["captured_utc"])] == [3.5,None]
    assert view(c,source,"2020-01-01T00:00Z") == []
    with pytest.raises(ValueError,match="later"):
        view(c,source,"2099-01-01T00:00Z")


def test_capture_no_key_and_no_replay_refetch(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    with pytest.raises(ValueError,match="server-side"):
        macro.macro_vintages(macro.MacroConfig(provider="fred"))
    with pytest.raises(ValueError,match="loaded"):
        macro.macro_vintages(macro.MacroConfig(snapshot_id="0"*64))


@pytest.mark.parametrize("bad",["hash","overlap","number","count","series","provider_limit","extra_page"])
def test_reject_invalid_archive(bad):
    c = macro.MacroConfig(provider="fred")
    payload = fred_page()
    if bad == "overlap":
        payload["observations"][1]["realtime_start"] = "2020-05-14"
    if bad == "number":
        payload["observations"][0]["value"] = "nan"
    if bad == "count":
        payload["count"] += 1
    if bad == "provider_limit":
        payload["count"] = 85_000
    s = archive(c,payload)
    if bad == "hash":
        s["pages"][0]["utf8"] += " "
    if bad == "series":
        s["request"]["series"] = "OTHER"
    if bad == "extra_page":
        s["pages"].append(copy.deepcopy(s["pages"][0]))
    with pytest.raises(ValueError):
        macro.macro_vintages(c,frozen_source=s)


def test_bounded_retry_and_sanitized_provider_failure(monkeypatch):
    responses = [429,200]
    class Reply:
        headers = {"Retry-After":"0"}
        def __init__(self): self.status_code = responses.pop(0)
        def __enter__(self): return self
        def __exit__(self,*_): return False
        def iter_content(self,*_): yield b'{"ok":true}'
    monkeypatch.setattr(macro.requests,"get",lambda *a,**kw: Reply())
    assert macro._download(macro.FRED,{},lambda: False,"secret") == '{"ok":true}'
    assert not responses
    def offline(*a,**kw):
        raise macro.requests.ConnectionError("https://api.stlouisfed.org?api_key=secret")
    monkeypatch.setattr(macro.requests,"get",offline)
    with pytest.raises(ValueError,match="connection failed") as err:
        macro._download(macro.FRED,{},lambda: False,"secret")
    assert "secret" not in str(err.value)


def test_registered_capture_snapshot_and_export_replay(tmp_path, monkeypatch):
    from evidence.storage import Store
    from qresearch.replay import replay
    from qresearch.service import run

    c = macro.MacroConfig(provider="fred", decision_utc="2020-04-01T12:00:00Z")
    source = archive(c, fred_page())
    monkeypatch.setattr(macro, "_capture", lambda *_: source)
    db = Store(tmp_path/"evidence")
    def save(config):
        return run(db, "macro-vintages", config, lambda: False, lambda *_: None)
    first = save(c)
    monkeypatch.setattr(macro, "_capture", lambda *_: pytest.fail("Frozen query contacted provider"))
    second = save(c.model_copy(update=dict(snapshot_id=first,decision_utc="2020-06-01T12:00:00Z")))
    assert db.get(first)["results"]["Macro observations"]["observations"][0]["value"] == 2.5
    assert db.get(second)["results"]["Macro observations"]["observations"][0]["value"] == 3.1
    assert db.get(second)["source"] == db.get(first)["source"]
    for key in (first, second):
        path = tmp_path/(key+".json")
        path.write_text(json.dumps(db.get(key)), encoding="utf-8")
        assert replay(path)["exact"]
