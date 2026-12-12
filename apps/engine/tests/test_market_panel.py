"""Calendar, information-set, corporate-action and quotation-unit invariants."""
from copy import deepcopy
from datetime import date, timedelta

import pytest

from evidence.storage import Store, digest
from qresearch.history import load_history
from qresearch.market_panel import MarketPanelConfig, normalize_panel


DAYS = [(date(2024,1,1) + timedelta(days=i)).isoformat() for i in range(40)]
HEADER = "session,observed_at,available_at,close,split_ratio,cash_dividend"


def quoted(day, price, *, observed="15:00Z", available="15:05Z", split=1, dividend=0):
    return f"{day},{day}T{observed},{day}T{available},{price},{split},{dividend}"


def instrument(symbol, kind, currency, values, basis="price_only", fx_base=None):
    provider = dict(provider="source1", source_note="Artificial fixture quoted at a declared close",
                    capture_at="2024-04-01T00:00Z",
                    terms=dict(instrument_id=symbol, calendar="Fixture calendar", currency=currency,
                               asset_kind=kind, basis=basis, fx_base=fx_base, mode="synthetic"),
                    csv="\n".join([HEADER,*values]))
    return dict(symbol=symbol, providers=[provider])


def flat(symbol="E", price=100, currency="USD", **kwargs):
    return instrument(symbol,"equity",currency,[quoted(d,price) for d in DAYS],**kwargs)


def request(*instruments, assets=None, **kwargs):
    return dict(currency="USD", calendar_note="Artificial calendar with explicitly scheduled daily closes",
                grid_csv="session,decision_at\n"+"\n".join(f"{d},{d}T16:00Z" for d in DAYS),
                instruments=list(instruments), assets=assets or [i["symbol"] for i in instruments], **kwargs)


def run(payload):
    return normalize_panel(MarketPanelConfig.model_validate(payload))


def test_source_terms_and_query_are_unambiguous():
    def amend_terms(**changes):
        asset=flat()
        asset["providers"][0]["terms"].update(changes)
        return asset
    def amend_source(**changes):
        asset=flat()
        asset["providers"][0].update(changes)
        return asset
    two=flat()
    two["providers"].append(deepcopy(two["providers"][0]))
    alias=flat("B")
    alias["providers"][0]["terms"]["instrument_id"]="E"
    for payload,reason in [
        (request(amend_terms(asset_kind="fx",fx_base="USD")),"distinct fx_base"),
        (request(amend_terms(fx_base="EUR")),"Only FX"),
        (request(amend_terms(asset_kind="index",basis="raw_actions")),"Raw distributions"),
        (request(amend_source(source_note=" "*20)),"Describe the data source"),
        (request(amend_source(source_url="https://vendor.invalid/path?token=fixture")),"attribution URL"),
        (request(two),"distinct name"),
        (request(flat(),alias),"canonical instrument"),
        (request(flat(),assets=["E","E"]),"distinct assets"),
        (request(flat(),fx_rates={"EUR":"FX"}),"required FX"),
        (dict(request(flat()),calendar_note=" " * 20),"calendar"),
        (request(flat(),view="as_of_capture"),"as_of_utc"),
        (request(flat(),view="as_of_capture",as_of_utc="2023-01-01T00:00Z"),"capture cutoff"),
    ]:
        with pytest.raises(ValueError,match=reason):
            run(payload)


def test_ordered_grid_bounds_and_provider_capture_clocks():
    base=request(flat())
    rows=base["grid_csv"].splitlines()
    for grid,reason in [
        ("symbol,date\nA,2020-01-01","Expected CSV"),
        ("\n".join([rows[0],rows[1]+",extra",*rows[2:]]),"number of fields"),
        ("\n".join([rows[0],rows[1],rows[1],*rows[3:]]),"must increase"),
        ("\n".join(rows[:-1]),"40"),
        (base["grid_csv"].replace(DAYS[0]+",","20240101,",1),"YYYY-MM-DD"),
        (base["grid_csv"].replace(DAYS[0]+"T16:00Z","bad",1),"ISO timestamp"),
    ]:
        with pytest.raises(ValueError,match=reason):
            run(dict(base,grid_csv=grid))
    base["instruments"][0]["providers"][0]["capture_at"]="2099-01-01T00:00Z"
    with pytest.raises(ValueError,match="future"):
        run(base)
    with pytest.raises(InterruptedError):
        normalize_panel(MarketPanelConfig.model_validate(request(flat())),cancel=lambda:True)


def test_raw_actions_and_direct_inverse_fx_give_identical_reinvested_wealth():
    prices = [quoted(d,100 if i==0 else 49 if i==1 else 50, split=2 if i==1 else 1,
                     dividend=1 if i==1 else 0) for i,d in enumerate(DAYS)]
    asset = instrument("FUND","fund_nav","EUR",prices,"raw_actions")
    expected = [125.,100.,100*50/49.]
    for left,right in [("EUR","USD"),("USD","EUR")]:
        # EUR strengthens/weakens according to the marked conversion leg.
        fx = instrument("FX","fx",right,[quoted(d,p if left=="EUR" else 1/p)
                          for d,p in zip(DAYS,[1.25,*([1.]*39)])],fx_base=left)
        result = run(request(asset,fx,assets=["FUND"],fx_rates={"EUR":"FX"}))
        assert [row["FUND"] for row in result["results"]["History"]["observations"][:3]] == pytest.approx(expected)
        assert not result["source"]["share_execution_eligible"]
        assert result["source"]["decision_time_eligible"]
        assert result["synthetic"] and len(result["assets"])==1


def test_decision_clock_ignores_later_revision_but_vintage_replay_can_include_it():
    eq = flat(basis="raw_actions")
    src = eq["providers"][0]
    src["csv"] += "\n" + quoted(DAYS[0],999,available="17:00Z")
    payload = request(eq)
    result = run(payload)
    h = result["results"]["History"]
    assert h["observations"][0]["E"] == 100
    assert h["availability"][0]["available"]["E"] == DAYS[0]+"T15:05:00Z"
    assert result["source"]["instruments"]["E"]["attempts"][0]["revision_rows"] == 1
    assert result["source"]["share_execution_eligible"]
    latest = run(dict(payload,view="as_of_capture",as_of_utc="2024-03-15T00:00Z"))
    assert latest["results"]["History"]["observations"][0]["E"] == 999
    assert not latest["source"]["decision_time_eligible"]
    assert not latest["source"]["share_execution_eligible"]


def test_membership_and_split_keep_independent_effective_dates():
    rows = [quoted(d, 100 if i<5 else 50, split=2 if i==5 else 1) for i,d in enumerate(DAYS)]
    stock = instrument("X","equity","USD",rows,"raw_actions")
    add = dict(event_id="listed",instrument_id="X",symbol="X",state="member",
               available_at=DAYS[0]+"T09:00Z",effective_at=DAYS[0]+"T09:00Z",source="fixture register")
    exit_event = dict(add,event_id="exit",state="delisted",effective_at=DAYS[8]+"T09:00Z",
                      available_at=DAYS[6]+"T09:00Z")
    result = run(request(stock,membership_events=[add,exit_event]))
    ledger = result["results"]["Universe membership"]["observations"]
    assert ledger[7]["eligible"] and ledger[8]["unvalued_exit"]
    assert not result["source"]["fixed_membership_eligible"]
    assert {r["X"] for r in result["results"]["History"]["observations"]} == {100.}


def test_full_series_fallback_never_splices_and_retains_rejected_lineage():
    eq = flat(basis="raw_actions")
    primary = eq["providers"][0]
    alternate = deepcopy(primary)
    alternate.update(provider="source2",csv="\n".join([HEADER,*[quoted(d,75) for d in DAYS]]))
    primary["csv"] = primary["csv"].rsplit("\n",1)[0]
    eq["providers"].append(alternate)
    with pytest.raises(ValueError,match="explicitly"):
        run(request(eq))
    result = run(request(eq,fallback="complete_series"))
    lineage = result["source"]["instruments"]["E"]
    assert lineage["selected"]=="source2"
    assert lineage["attempts"][0]["first_unavailable"] == DAYS[-1]
    assert lineage["attempts"][1]["csv_sha256"] == digest(alternate["csv"].encode())
    assert {r["E"] for r in result["results"]["History"]["observations"]} == {75.}
    assert not result["source"]["decision_time_eligible"]
    alternate["terms"]["currency"]="EUR"
    with pytest.raises(ValueError,match="identical"):
        run(request(eq,fallback="complete_series"))


def test_provider_validation_errors_are_not_an_eligible_fallback():
    eq = flat()
    src = eq["providers"][0]
    eq["providers"].append(dict(src,provider="backup"))
    src["csv"] += "\n" + quoted(DAYS[0],200)
    with pytest.raises(ValueError,match="Revisions"):
        run(request(eq,fallback="complete_series"))


def test_async_closes_delayed_observations_and_zones():
    second = flat("B",basis="raw_actions")
    provider = second["providers"][0]
    provider["csv"] = provider["csv"].replace("T15:00Z","T16:00+02:00")
    result = run(request(flat(basis="raw_actions"),second))
    assert result["source"]["asynchronous_closes"]
    assert result["source"]["decision_time_eligible"]
    assert not result["source"]["share_execution_eligible"]
    provider["csv"] = provider["csv"].replace("15:05Z","16:05Z")
    with pytest.raises(ValueError,match="no complete"):
        run(request(second))


def test_panel_reuses_existing_fingerprint_store_and_history_reader(tmp_path):
    result = run(request(flat()))
    store = Store(tmp_path)
    key = store.put("quant_dataset",result)
    body, frame = load_history(store,key)
    assert store.put("quant_dataset",run(request(flat()))) == key
    assert frame.E.tolist() == [100]*40
    assert body["observations_sha256"] == digest(body["results"]["History"]["observations"])


@pytest.mark.parametrize("kind",["etf","index","commodity_spot","commodity_index","crypto","bond_price_index","fund_nav"])
def test_positive_price_and_index_coverage(kind):
    source = instrument("X",kind,"USD",[quoted(d,100+i) for i,d in enumerate(DAYS)])
    result = run(request(source))
    assert result["results"]["History"]["observations"][-1]["X"] ==139
    assert result["source"]["instruments"]["X"]["terms"]["asset_kind"] == kind
    assert not result["source"]["share_execution_eligible"]


@pytest.mark.parametrize("change,reason",[
    (lambda s:s.update(csv=s["csv"].replace(",100,1,0",",nan,1,0")),"finite"),
    (lambda s:s.update(csv=s["csv"].replace(",100,1,0",",0,1,0")),"positive"),
    (lambda s:s.update(csv=s["csv"].replace(",100,1,0",",100,2,0")),"corporate actions"),
    (lambda s:s.update(csv=s["csv"].replace("15:00Z","15:00")),"UTC offset"),
    (lambda s:s.update(csv=s["csv"].replace("15:05Z","14:00Z")),"timestamps"),
    (lambda s:s.update(source_url="https://user:pw@example.test/path"),"public HTTPS"),
])
def test_invalid_source_data_never_enters_snapshot(change,reason):
    eq = flat()
    change(eq["providers"][0])
    with pytest.raises(ValueError,match=reason):
        run(request(eq))


def test_cannot_omit_an_action_session_between_selected_marks():
    eq = flat(basis="raw_actions")
    # Replace the panel's day 20 with an extra day at the end, retaining 40 rows.
    more = "2024-02-10"
    eq["providers"][0]["csv"] += "\n"+quoted(more,100)
    eq["providers"][0]["csv"] = eq["providers"][0]["csv"].replace(quoted(DAYS[20],100),quoted(DAYS[20],50,split=2))
    payload = request(eq)
    payload["grid_csv"] = payload["grid_csv"].replace(f"{DAYS[20]},{DAYS[20]}T16:00Z\n","")+f"\n{more},{more}T16:00Z"
    with pytest.raises(ValueError,match="omits a corporate-action session"):
        run(payload)


def test_mixed_modes_and_incompatible_fx_are_rejected():
    eq = flat(currency="EUR")
    leg = instrument("F","fx","JPY",[quoted(d,150) for d in DAYS],fx_base="USD")
    with pytest.raises(ValueError,match="oriented pair"):
        run(request(eq,leg,assets=["E"],fx_rates={"EUR":"F"}))
    leg["providers"][0]["terms"].update(currency="EUR",mode="simulated")
    with pytest.raises(ValueError,match="same declared data mode"):
        run(request(eq,leg,assets=["E"],fx_rates={"EUR":"F"}))


def test_vendor_back_adjustment_requires_one_common_vintage():
    eq = flat(basis="adjusted_total_return")
    with pytest.raises(ValueError,match="Back-adjusted prices"):
        run(request(eq))
    with pytest.raises(ValueError,match="covered by each source capture"):
        run(request(eq,view="as_of_capture",as_of_utc="2024-04-02T00:00Z"))
    result = run(request(eq,view="as_of_capture",as_of_utc="2024-04-01T00:00Z"))
    assert not result["source"]["decision_time_eligible"]


def test_future_price_or_action_cannot_rewrite_earlier_levels():
    eq = flat(basis="raw_actions")
    original = run(request(eq))
    provider = eq["providers"][0]
    provider["csv"] = provider["csv"].replace(quoted(DAYS[-1],100),quoted(DAYS[-1],15,split=10,dividend=.10))
    revised = run(request(eq))
    historical = original["results"]["History"]["observations"]
    changed = revised["results"]["History"]["observations"]
    assert historical[:-1] == changed[:-1]
    assert changed[-1]["E"] == pytest.approx(151.)
    assert not revised["source"]["share_execution_eligible"]


def test_csv_source_digest_preserves_bom_crlf_and_trailing_newline():
    eq = flat()
    provider = eq["providers"][0]
    original = provider["csv"]
    provider["csv"] = "\ufeff" + original.replace("\n", "\r\n") + "\r\n"
    result = run(request(eq))
    receipt = result["source"]["instruments"]["E"]["attempts"][0]
    assert receipt["csv_sha256"] == digest(provider["csv"].encode("utf8"))
    assert receipt["csv_sha256"] != digest(original.encode("utf8"))
    assert result["results"]["History"]["observations"][0]["E"] == 100
