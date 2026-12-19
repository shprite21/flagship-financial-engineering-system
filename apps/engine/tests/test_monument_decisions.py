"""Contract, time and economics checks for the research-only option decision replay."""
from datetime import timedelta
import json
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import api, decisions as d, snapshots, tape


@pytest.fixture
def fixture(tmp_path):
    store = Store(tmp_path)
    anchor = snapshots.publish(store, SyntheticChain(), "weekly", "fresh")
    chosen = next(x.instrument for x in anchor.chain.legs if x.instrument.strike == 25000 and x.instrument.side == "CE")
    frame = tape.create(store, tape.Request(anchor=anchor.id, contract=chosen.contract, latency="regular"))
    return store, frame, d.path(store,frame.id)


def receipt(q, event, seq, bid, ask, *, delay=1, size=None):
    fields = dict(event=event, received=event+timedelta(milliseconds=delay), sequence=seq, bid=bid, ask=ask)
    if size is not None:
        fields.update(bid_size=size, ask_size=size)
    return q.model_copy(update=fields)


def test_issue_only_binds_observed_prefix(fixture):
    store, frame, ev = fixture
    package = d.create(store,d.Request(tape=frame.id,minute=30))
    issue = package.issue
    assert issue.execution == "disabled" and issue.signal == "NO SIGNAL"
    assert tuple(c.side for c in issue.legs) == ("CE","PE")
    assert all(len(p.scenario_pnl_inr)==6 for p in issue.legs)
    assert all(p.quote.received <= issue.cutoff for p in issue.legs)
    assert issue.horizon - issue.cutoff == timedelta(minutes=15)
    last = ev.samples[-1]
    future_changed = ev.model_copy(update={"samples":(*ev.samples[:-1],last.model_copy(update={
         "spot":last.spot.model_copy(update={"value":9000.})}))})
    assert d.observed_issue(future_changed,30) == issue
    anchor = ev.samples[119]
    late = anchor.model_copy(update={"CE":anchor.CE.model_copy(update={"received":issue.cutoff+timedelta(microseconds=1)})})
    altered = ev.model_copy(update={"samples":(*ev.samples[:119],late,*ev.samples[120:])})
    blocked = d.observed_issue(altered,30)
    assert blocked.legs[0].quote is None and "missing_quote" in blocked.legs[0].reasons
    assert blocked.legs[1] == issue.legs[1]
    expr = late.model_copy(update={"CE":late.CE.model_copy(update={"received":issue.cutoff})})
    at = ev.model_copy(update={"samples":(*ev.samples[:119],expr,*ev.samples[120:])})
    # Receipt at the cutoff is known, but this 15-second transport delay still fails the age check.
    at_quote = d.observed_issue(at,30).legs[0]
    assert at_quote.quote is not None and "stale_quote" in at_quote.reasons


def test_midpoint_false_profit_and_uncertain_exit(fixture):
    _, _, ev = fixture
    issue = d.observed_issue(ev,30)
    quote = issue.legs[0].quote
    t, due = issue.cutoff, issue.horizon
    one = d.cash_quantity(issue.terms.legs[0])
    first = receipt(quote,t+d.LATENCY,1000,98.,102.)
    stop = receipt(quote,due+d.LATENCY,1001,100.,104.)
    late_better = receipt(quote,t+d.LATENCY+timedelta(milliseconds=20),1002,99.,101.)
    early = receipt(quote,t,999,96.,97.)
    assert d.first_quote(issue.terms.legs[0], (early,late_better,first), t+d.LATENCY) == first
    for replacement in (
        first.model_copy(update={"instrument_version":"1"*64}),
        first.model_copy(update={"ask_size":issue.terms.legs[0].instrument.lot-1}),
        first.model_copy(update={"bid":103.}),
        first.model_copy(update={"bid":102.}),
        first.model_copy(update={"bid":98.001}),
        first.model_copy(update={"received":first.event-timedelta(microseconds=1)}),
        receipt(quote,t+d.LATENCY,1000,98.,102.,delay=3001),
    ):
        assert d.first_quote(issue.terms.legs[0],(replacement,),t+d.LATENCY) is None
    scored = d.score(issue,((late_better,first,stop),()))
    line = scored.outcomes[0]
    assert line.status == "matured" and line.entry == first and line.exit == stop
    assert line.midpoint_pnl_inr == 2*one
    assert line.net_inr == -2*one-40
    assert line.stressed_inr == pytest.approx(line.net_inr-2*one*issue.terms.legs[0].instrument.tick,abs=.005)
    censored = d.score(issue,((first,),())).outcomes[0]
    assert censored.status=="unpriced_exit" and censored.net_inr is None
    assert censored.conservative_floor_inr < -102*one
    assert d.score(issue,((),())).outcomes[0].status=="no_entry"
    with pytest.raises(ValueError,match="Duplicate"):
        d.score(issue,((first,first),()))
    with pytest.raises(ValueError,match="outside"):
        d.score(issue,((first,early),()))


def test_export_reloads_from_registry_and_cli(fixture, tmp_path):
    store, frame, _ = fixture
    frozen = d.create(store,d.Request(tape=frame.id,minute=30))
    assert d.read(store,frozen.id) == frozen
    replay = d.review(store,frozen.id,d.Reveal(tape=frame.id))
    assert replay.id != frozen.id
    assert replay.review.issue_id == frozen.id
    assert replay.issue == frozen.issue and d.read(store,frozen.id) == frozen
    assert all(r.status=="matured" for r in replay.review.outcomes)
    for x in (frozen,replay):
        raw = d.export(store,x.id)
        assert d.verify(raw) == x
        dest = tmp_path/"decision.json"
        dest.write_bytes(raw)
        check = subprocess.check_output([sys.executable,"-B","-m","monument.decisions",str(dest)])
        assert json.loads(check)["id"] == x.id
        with pytest.raises(ValueError):
            d.verify(raw.replace(b'"fee_paise_per_side":2000',b'"fee_paise_per_side":1000'))
    changed = tape.create(store,tape.Request(anchor=frame.request.anchor,contract=frame.model.put,latency="delayed"))
    early = d.create(store,d.Request(tape=changed.id,minute=17))
    assert early.issue.legs[1].quote is None
    with pytest.raises(ValueError,match="prefix"):
        d.review(store,early.id,d.Reveal(tape=frame.id))


def test_http_bounded_create_reveal_read_and_download(fixture):
    store, frame, _ = fixture
    app=FastAPI()
    app.include_router(api.routes(lambda: store))
    c=TestClient(app)
    root="/api/research/monument/decisions"
    for value in (dict(minute=45,tape=frame.id),dict(minute=30,tape=frame.id,provider="live")):
        assert c.post(root,json=value).status_code==422
    created=c.post(root,json=dict(minute=30,tape=frame.id))
    assert created.status_code==200,created.text
    issue=created.json()
    assert issue["review"] is None and issue["issue"]["signal"]=="NO SIGNAL"
    assert c.get(root+"/"+issue["id"]).json()==issue
    assert c.post(root+"/"+issue["id"]+"/orders",json={}).status_code==404
    shown=c.post(root+"/"+issue["id"]+"/reviews",json=dict(tape=frame.id))
    assert shown.status_code==200,shown.text
    review=shown.json()
    raw=c.get(root+"/"+review["id"]+"/export")
    assert raw.status_code==200
    assert raw.headers["Content-Disposition"]==f'attachment; filename="monument-decision-{review["id"]}.json"'
    assert d.verify(raw.content).issue.execution=="disabled"
    assert c.get(root+"/"+"0"*64).status_code==404
