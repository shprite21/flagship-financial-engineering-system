"""Golden offline Upstox chain tests. No test makes a real network call."""
from datetime import datetime, timedelta, timezone
import dataclasses
from decimal import Decimal
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from data import upstox_private_chain as u
from evidence.storage import canonical

DUMMY = "not-a-real-analytics-token"


def replace_content(fetched, data):
    return dataclasses.replace(fetched,body=canonical(data).encode())


def get_rows(fetched):
    return json.loads(fetched.body)


def test_golden_normalizes_exact_prices_counts_quality_and_clocks():
    expiry, metadata, chain = u.golden()
    data=u.normalize(expiry,metadata,chain,"synthetic-golden")
    assert data.body.strikes[0].ce.book.bid==Decimal("100.05")
    assert data.body.contracts[0].provider_tick_size_unscaled==5
    assert tuple(r.underlying_spot_reported for r in data.body.strikes)==(Decimal("25055.3"),Decimal("25055.35"))
    assert data.body.chain_request.received_at==chain.received_at
    assert data.body.contract_request.received_at==metadata.received_at
    assert not data.body.exchange_event_time and not data.body.exchange_sequence
    receipt=u.receipt(data)
    assert receipt["counts"]==dict(absent_legs=1,contract_master=4,contracts_observed=3,
                                   crossed_books=1,locked_books=0,master_unseen_contracts=1,
                                   strikes=2,two_sided_books=1,unavailable_books=1)
    assert receipt["clock"]=="local_http_receipt_only" and receipt["received_at"]=="2099-01-10T05:00:03Z"
    out=canonical(receipt)
    assert "100.05" not in out and "NSE_FO|" not in out and "25055" not in out
    assert receipt["authorization"]=="golden_fixture_only" and receipt["execution"]=="disabled"


@pytest.mark.parametrize("corruption",["swap","orphan","repeat","variant","expiry","bool","fraction",
                                       "string_price","duplicate_key","nan","clock"])
def test_declines_provider_scope_identity_and_wire_conflicts(corruption):
    expiry,metadata,chain=u.golden()
    data=get_rows(chain)
    row=data["data"][0]
    if corruption=="swap":
        row["call_options"],row["put_options"]=row["put_options"],row["call_options"]
    if corruption=="orphan":
        row["call_options"]["instrument_key"]="NSE_FO|999044"
    if corruption=="repeat":
        data["data"]=(row,row)
    if corruption=="variant":
        row["underlying_key"]="NSE_INDEX|Nifty Bank"
    if corruption=="expiry":
        row["expiry"]="2099-01-01"
    if corruption=="bool":
        row["call_options"]["market_data"]["bid_qty"]=True
    if corruption=="fraction":
        row["call_options"]["market_data"]["ask_qty"]=1.1
    if corruption=="string_price":
        row["call_options"]["market_data"]["ask_price"]="101.2"
    rebuilt=replace_content(chain,data)
    if corruption=="duplicate_key":
        rebuilt=dataclasses.replace(rebuilt,body=b'{"status":"success","status":"success","data":[]}')
    if corruption=="nan":
        rebuilt=dataclasses.replace(rebuilt,body=b'{"status":"success","data":[{"strike_price":NaN}]}')
    if corruption=="clock":
        rebuilt=dataclasses.replace(rebuilt,request_started_at=metadata.request_started_at)
    with pytest.raises(u.CaptureError):
        u.normalize(expiry,metadata,rebuilt,"synthetic-golden")


def test_no_guess_for_absent_crossed_locked_or_undocumented_extension():
    expiry,meta,quote=u.golden()
    raw=get_rows(quote)
    q=raw["data"][0]["call_options"]
    q["market_data"]["bid_price"]=q["market_data"]["ask_price"]
    q["option_greeks"]={"iv":231.5,"delta":.53}
    q["market_data"]["exchange_time"]="2099-01-13T05:00:00Z"
    raw["authorization_blob"]="do-not-persist"
    saved=u.normalize(expiry,meta,replace_content(quote,raw),"synthetic-golden")
    body=u.package_bytes(saved)
    assert u.receipt(saved)["counts"]["locked_books"]==1
    assert all(x not in body for x in (b"231.5",b"do-not-persist",b"exchange_time"))
    assert saved.body.strikes[1].ce.book.bid==0 and saved.body.strikes[1].ce.quality()=="unavailable"


class Response:
    def __init__(self,status,raw,headers=None):
        self.status=status
        self.raw=raw
        self.headers=headers if headers is not None else {"Content-Type":"application/json"}
        self.read_sizes=[]
    def getheader(self,n):
        return self.headers.get(n)
    def read(self,size):
        self.read_sizes.append(size)
        return self.raw[:size]


class Connection:
    def __init__(self, response, calls):
        self.response=response
        self.calls=calls
    def request(self, method, path, headers):
        self.calls.append(("request",method,path,headers))
    def getresponse(self):
        return self.response
    def close(self):
        self.calls.append(("close",))


def mock_response(response,calls,monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY","https://untrusted.invalid:8433")
    monkeypatch.setenv("HTTP_PROXY","https://untrusted.invalid:8433")
    monkeypatch.setenv("SSLKEYLOGFILE","/should-not-be-used")
    def factory(host,port,**kwargs):
        calls.append(("open",host,port,kwargs))
        return Connection(response,calls)
    return factory


def test_https_scope_headers_tls_and_explicit_query_without_ambient_proxy(monkeypatch):
    expiry,metadata,_=u.golden()
    response=Response(200,metadata.body)
    calls=[]
    factory=mock_response(response,calls,monkeypatch)
    marks=iter((metadata.request_started_at,metadata.received_at))
    got=u.fetch(u.CONTRACTS,expiry,DUMMY,connection=factory,utcnow=lambda:next(marks))
    assert got==metadata and len(calls)==3 and calls[-1]==("close",)
    _,host,port,opts=calls[0]
    assert host=="api.upstox.com" and port==443
    assert opts["context"].check_hostname and opts["context"].verify_mode==ssl.CERT_REQUIRED
    assert opts["context"].keylog_filename is None
    _,method,path,headers=calls[1]
    parsed=urlsplit(path)
    assert method=="GET" and parsed.path==u.CONTRACTS
    assert parse_qs(parsed.query)=={"instrument_key":["NSE_INDEX|Nifty 50"],"expiry_date":[expiry.isoformat()]}
    assert headers["Authorization"]=="Bearer "+DUMMY and DUMMY not in path
    assert response.read_sizes==[u.MAX_WIRE+1]
    with pytest.raises(u.CaptureError,match="unsupported"):
        u.fetch("/v2/order/place",expiry,DUMMY,connection=lambda *_:pytest.fail("opened connection"))
    with pytest.raises(u.CaptureError,match="without_whitespace"):
        u.fetch(u.CHAIN,expiry,"bad\r\ninjection",connection=lambda *_:pytest.fail("opened connection"))


@pytest.mark.parametrize("status,code",[(301,"no_retry_or_redirect"),(307,"no_retry_or_redirect"),
                                       (401,"permission_rejected"),(403,"permission_rejected"),
                                       (429,"rate_limited_no_retry"),(503,"no_retry_or_redirect")])
def test_no_redirect_retry_raw_error_or_token_leak(status,code,monkeypatch):
    expiry,_,_=u.golden()
    calls=[]
    response=Response(status,DUMMY.encode(),{"Location":"https://other.invalid/private?secret="+DUMMY})
    connection=mock_response(response,calls,monkeypatch)
    with pytest.raises(u.CaptureError,match=code) as exc:
        u.fetch(u.CHAIN,expiry,DUMMY,connection=connection)
    assert [x[0] for x in calls]==["open","request","close"]
    assert response.read_sizes==[]
    assert DUMMY not in str(exc.value) and "other.invalid" not in str(exc.value)


def test_at_most_two_matched_requests_and_fail_early_on_wrong_metadata():
    expiry,metadata,chain=u.golden()
    calls=[]
    def local(endpoint,date,token):
        assert token==DUMMY and date==expiry
        calls.append(endpoint)
        return {u.CONTRACTS:metadata,u.CHAIN:chain}[endpoint]
    p=u.capture(expiry,DUMMY,transport=local,utcnow=lambda:chain.received_at)
    assert calls==[u.CONTRACTS,u.CHAIN]
    assert u.receipt(p)["authorization"]=="http_response_accepted"
    bad=get_rows(metadata)
    bad["data"][1]["exchange"]="BSE"
    calls.clear()
    def reject(endpoint,*_):
        calls.append(endpoint)
        return replace_content(metadata,bad)
    with pytest.raises(u.CaptureError,match="unexpected_contract_scope"):
        u.capture(expiry,DUMMY,transport=reject,utcnow=lambda:chain.received_at)
    assert calls==[u.CONTRACTS]


def test_private_storage_no_overwrite_and_canonical_check(tmp_path, monkeypatch):
    # Some test runners mount a read-only .git sandbox marker at the OS temp
    # root. Isolate outside fixture ancestors only; the test-created Git
    # directory below is still real and must be blocked by production code.
    existing = type(tmp_path).exists
    fixture_boundary = {parent / ".git" for parent in tmp_path.parents}

    def fixture_exists(path):
        return False if path in fixture_boundary else existing(path)

    monkeypatch.setattr(type(tmp_path), "exists", fixture_exists)
    expiry,metadata,chain=u.golden()
    item=u.normalize(expiry,metadata,chain,"private-live-rest-response")
    owner=tmp_path/"private"
    owner.mkdir(mode=0o700)
    path=u.persist(item,owner)
    if os.name=="posix":
        assert (path.stat().st_mode&0o777)==0o600
    assert u.inspect_file(path)==u.receipt(item)
    with pytest.raises(u.CaptureError,match="already_exists"):
        u.persist(item,owner)
    bad=owner/"changed.json"
    bad.write_bytes(path.read_bytes()+b"\n")
    with pytest.raises(u.CaptureError,match="integrity_failed"):
        u.inspect_file(bad)
    fake_repo=tmp_path/"tracked"
    fake_repo.mkdir(mode=0o700)
    (fake_repo/".git").mkdir()
    with pytest.raises(u.CaptureError,match="outside_version_control"):
        u.persist(item,fake_repo)
    if os.name=="posix":
        alias=tmp_path/"alias"
        alias.symlink_to(owner,target_is_directory=True)
        with pytest.raises(u.CaptureError,match="symlinks_or_reparse"):
            u.persist(item,alias)
        os.chmod(owner,0o755)
        with pytest.raises(u.CaptureError,match="owner_only"):
            u.persist(item,owner)


def test_fixture_cli_is_redacted_and_derives_no_real_connection():
    cmd=[sys.executable,"-B","-m","data.upstox_private_chain"]
    p=subprocess.run([*cmd,"fixture"],check=True,capture_output=True)
    expected=u.receipt(u.normalize(*u.golden(),"synthetic-golden"))
    assert json.loads(p.stdout)==expected and not p.stderr
    test_proc=subprocess.run([*cmd,"fixture","--token",DUMMY],capture_output=True)
    assert test_proc.returncode==2 and DUMMY.encode() not in test_proc.stderr
