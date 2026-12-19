"""Owner-local one-expiry Upstox REST read. No orders, browser route or upload."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import getpass
import http.client
import json
import os
from pathlib import Path
import ssl
import stat
import sys
import tempfile
import warnings
from typing import Annotated, Literal
from urllib.parse import urlencode

from pydantic import Field, ValidationError, model_validator

from data.index_chain import Count, Digest, Instant, Record
from evidence.storage import canonical, digest

HOST = "api.upstox.com"
UNDERLYING = "NSE_INDEX|Nifty 50"
CONTRACTS = "/v2/option/contract"
CHAIN = "/v2/option/chain"
TOKEN_ENV = "FES_UPSTOX_ANALYTICS_TOKEN"
POLICY = "https://upstox.com/developer/api-documentation/api-usage-policy/"
MAX_WIRE = 4_000_000
MAX_NORMALIZED = 4_000_000
MAX_ROWS = 1500
SOCKET_TIMEOUT = 10
IST = timezone(timedelta(hours=5, minutes=30))
KIND = "upstox-owner-private-nifty-rest-snapshot-v1"
RECEIPT = "upstox-owner-private-nifty-rest-receipt-v1"
Classification = Literal["synthetic-golden", "private-live-rest-response"]
Key = Annotated[str, Field(pattern=r"^NSE_FO\|[0-9]{1,16}$")]
Price = Annotated[Decimal, Field(ge=0, le=10**8, max_digits=17, decimal_places=8)]
Positive = Annotated[Decimal, Field(gt=0, le=10**8, max_digits=17, decimal_places=8)]
Lot = Annotated[int, Field(ge=1, le=10**6)]
Side = Literal["CE","PE"]


class CaptureError(ValueError):
    """Known sanitized error code. Never display transport or validation bodies."""


class Clock(Record):
    request_started_at: Instant
    received_at: Instant
    response_sha256: Digest

    @model_validator(mode="after")
    def ordered(self):
        if self.received_at < self.request_started_at:
            raise CaptureError("local_response_clock_reversed")
        return self


class Contract(Record):
    instrument_key: Key
    expiry: date
    strike: Positive
    side: Side
    lot_size: Lot
    minimum_lot: Lot | None
    freeze_quantity: Count | None
    provider_tick_size_unscaled: Positive
    weekly: bool | None


class Book(Record):
    bid: Price | None
    ask: Price | None
    bid_quantity_native: Count | None
    ask_quantity_native: Count | None
    last: Price | None
    close: Price | None
    volume_native: Count | None
    oi_native: Count | None
    previous_oi_native: Count | None

    def quality(self):
        if not self.bid or not self.ask:
            return "unavailable"
        if self.bid > self.ask:
            return "crossed"
        if self.bid == self.ask:
            return "locked"
        if not self.bid_quantity_native or not self.ask_quantity_native:
            return "unavailable"
        return "two_sided"


class Leg(Record):
    instrument_key: Key
    book: Book | None

    def quality(self):
        return "unavailable" if self.book is None else self.book.quality()


class Strike(Record):
    strike: Positive
    underlying_spot_reported: Positive | None
    ce: Leg | None
    pe: Leg | None


class Snapshot(Record):
    schema_version: Literal[1] = 1
    classification: Classification
    scope: Literal["owner-private"] = "owner-private"
    provider: Literal["upstox"] = "upstox"
    underlying_key: Literal["NSE_INDEX|Nifty 50"] = UNDERLYING
    policy: Literal["https://upstox.com/developer/api-documentation/api-usage-policy/"] = POLICY
    expiry: date
    source_sha256: Digest
    contract_request: Clock
    chain_request: Clock
    exchange_event_time: Literal[False] = False
    exchange_sequence: Literal[False] = False
    execution: Literal["disabled"] = "disabled"
    contracts: tuple[Contract,...] = Field(min_length=1, max_length=2*MAX_ROWS)
    strikes: tuple[Strike,...] = Field(min_length=1, max_length=MAX_ROWS)

    @model_validator(mode="after")
    def consistent(self):
        if self.contract_request.received_at > self.chain_request.request_started_at:
            raise CaptureError("contract_response_not_available_before_chain")
        master={m.instrument_key:m for m in self.contracts}
        if (len(master)!=len(self.contracts) or
                len({(c.strike,c.side) for c in self.contracts})!=len(master)
                or any(c.expiry!=self.expiry for c in self.contracts)):
            raise CaptureError("contract_master_identity_conflict")
        if tuple(sorted(master)) != tuple(c.instrument_key for c in self.contracts):
            raise CaptureError("noncanonical_contract_order")
        strikes=tuple(r.strike for r in self.strikes)
        if sorted(set(strikes))!=list(strikes):
            raise CaptureError("duplicate_or_unsorted_strike")
        used=set()
        for row in self.strikes:
            for side,leg in (("CE",row.ce),("PE",row.pe)):
                if leg is None:
                    continue
                m=master.get(leg.instrument_key)
                if m is None or (m.strike,m.side)!=(row.strike,side) or leg.instrument_key in used:
                    raise CaptureError("chain_leg_does_not_match_contract_master")
                used.add(leg.instrument_key)
        if not used:
            raise CaptureError("no_identified_option_legs")
        return self


class Package(Record):
    id: Digest
    body: Snapshot


@dataclass(frozen=True,repr=False)
class Fetched:
    body: bytes
    request_started_at: datetime
    received_at: datetime

    def clock(self):
        return Clock(request_started_at=self.request_started_at,received_at=self.received_at,
                     response_sha256=digest(self.body))


def exact_date(value):
    try:
        parsed=date.fromisoformat(value)
        if parsed.isoformat()!=value:
            raise ValueError
        return parsed
    except (ValueError,TypeError):
        raise CaptureError("expiry_must_be_explicit_yyyy_mm_dd") from None


def _pairs(entries):
    obj={}
    for key,value in entries:
        if key in obj:
            raise CaptureError("duplicate_provider_json_key")
        obj[key]=value
    return obj


def _number(value):
    if len(value)>42:
        raise CaptureError("provider_numeric_encoding_out_of_bounds")
    d=Decimal(value)
    if not d.is_finite() or abs(d.as_tuple().exponent)>99:
        raise CaptureError("invalid_provider_number")
    return d


def _decoder(raw, limit):
    if len(raw)>MAX_WIRE:
        raise CaptureError("provider_body_exceeds_local_bound")
    try:
        value=json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs,parse_float=_number,
                         parse_int=lambda x:int(_number(x)),parse_constant=_number)
    except CaptureError:
        raise
    except (UnicodeError,ValueError,ArithmeticError,RecursionError):
        raise CaptureError("malformed_provider_json") from None
    if not isinstance(value,dict) or value.get("status")!="success":
        raise CaptureError("provider_status_not_success")
    rows=value.get("data")
    if not isinstance(rows,list) or not 1 <= len(rows) <= limit or any(not isinstance(v,dict) for v in rows):
        raise CaptureError("provider_rows_missing_or_out_of_bounds")
    return rows


def _decimal(value):
    if value is None:
        return None
    if type(value) not in {int,Decimal}:
        raise CaptureError("provider_field_not_numeric")
    return Decimal(value)


def _integer(value):
    if value is None:
        return None
    d=_decimal(value)
    if d!=d.to_integral_value() or d < 0 or d > 10**12:
        raise CaptureError("provider_count_not_nonnegative_whole_units")
    return int(d)


def _contract(row, expiry):
    if (row.get("expiry")!=expiry.isoformat() or row.get("underlying_key")!=UNDERLYING
            or row.get("segment")!="NSE_FO" or row.get("exchange")!="NSE"):
        raise CaptureError("unexpected_contract_scope")
    key=row.get("instrument_key")
    token=row.get("exchange_token")
    if type(token) is int:
        token=str(token)
    if not isinstance(key,str) or token!=key.split("|",1)[-1]:
        raise CaptureError("contract_exchange_token_mismatch")
    return Contract(instrument_key=key,expiry=expiry,strike=_decimal(row.get("strike_price")),
                    side=row.get("instrument_type"),lot_size=_integer(row.get("lot_size")),
                    minimum_lot=_integer(row.get("minimum_lot")),freeze_quantity=_integer(row.get("freeze_quantity")),
                    provider_tick_size_unscaled=_decimal(row.get("tick_size")),weekly=row.get("weekly"))


def _leg(row):
    if row is None or row=={}:
        return None
    if not isinstance(row,dict):
        raise CaptureError("malformed_chain_leg")
    market=row.get("market_data")
    if market is None or market=={}:
        book=None
    elif isinstance(market,dict):
        book=Book(
            bid=_decimal(market.get("bid_price")),ask=_decimal(market.get("ask_price")),
            bid_quantity_native=_integer(market.get("bid_qty")),ask_quantity_native=_integer(market.get("ask_qty")),
            last=_decimal(market.get("ltp")),close=_decimal(market.get("close_price")),
            volume_native=_integer(market.get("volume")),oi_native=_integer(market.get("oi")),
            previous_oi_native=_integer(market.get("prev_oi")),
        )
    else:
        raise CaptureError("malformed_chain_market_data")
    return Leg(instrument_key=row.get("instrument_key"),book=book)


def normalize(expiry, metadata, chain, classification):
    try:
        instruments=[_contract(r,expiry) for r in _decoder(metadata.body,2*MAX_ROWS)]
        rows=[]
        for row in _decoder(chain.body,MAX_ROWS):
            if row.get("expiry")!=expiry.isoformat() or row.get("underlying_key")!=UNDERLYING:
                raise CaptureError("unexpected_chain_scope")
            rows.append(Strike(strike=_decimal(row.get("strike_price")),
                               underlying_spot_reported=_decimal(row.get("underlying_spot_price")),
                               ce=_leg(row.get("call_options")),pe=_leg(row.get("put_options"))))
        snapshot=Snapshot(
            classification=classification,expiry=expiry,source_sha256=digest(Path(__file__).read_bytes()),
            contract_request=metadata.clock(),chain_request=chain.clock(),
            contracts=tuple(sorted(instruments,key=lambda m:m.instrument_key)),
            strikes=tuple(sorted(rows,key=lambda r:r.strike)),
        )
    except ValidationError:
        raise CaptureError("provider_schema_or_identity_failed") from None
    body=snapshot.model_dump(mode="json")
    return Package(id=digest(dict(kind=KIND,body=body)),body=snapshot)


def receipt(package):
    p=package.body
    observed=[leg for row in p.strikes for leg in (row.ce,row.pe) if leg is not None]
    statuses=[l.quality() for l in observed]
    is_fixture=p.classification=="synthetic-golden"
    return dict(schema=RECEIPT,classification=p.classification,scope="owner-private",provider="upstox",
                endpoint="GET /v2/option/chain",expiry=p.expiry.isoformat(),clock="local_http_receipt_only",
                request_started_at=p.chain_request.request_started_at.isoformat().replace("+00:00","Z"),
                received_at=p.chain_request.received_at.isoformat().replace("+00:00","Z"),
                exchange_event_time=False,exchange_sequence=False,identity_reconciled=True,execution="disabled",
                authorization="golden_fixture_only" if is_fixture else "http_response_accepted",
                snapshot_id=package.id,counts=dict(
                    contract_master=len(p.contracts),strikes=len(p.strikes),contracts_observed=len(observed),
                    absent_legs=2*len(p.strikes)-len(observed),two_sided_books=statuses.count("two_sided"),
                    unavailable_books=statuses.count("unavailable"),locked_books=statuses.count("locked"),
                    crossed_books=statuses.count("crossed"),master_unseen_contracts=len(p.contracts)-len(observed),
                ))


def _utcnow():
    return datetime.now(timezone.utc)


def _validated_token(token):
    if not isinstance(token,str) or not 1 <= len(token) <= 8192 or any(not "!" <= x <= "~" for x in token):
        raise CaptureError("set_local_read_only_analytics_token_without_whitespace")
    return token


def fetch(endpoint, expiry, token, *, connection=http.client.HTTPSConnection, utcnow=_utcnow):
    """Only official direct HTTPS and GET; no redirects, ambient proxies or retries."""
    if endpoint not in {CONTRACTS,CHAIN} or type(expiry) is not date:
        raise CaptureError("unsupported_private_rest_request")
    valid=_validated_token(token)
    started=utcnow()
    conn=None
    try:
        # Do not enable TLS key logging from ambient SSLKEYLOGFILE.
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        conn=connection(HOST,443,timeout=SOCKET_TIMEOUT,context=context)
        query=urlencode(dict(instrument_key=UNDERLYING,expiry_date=expiry.isoformat()))
        conn.request("GET",endpoint+"?"+query,headers={
            "Authorization":"Bearer "+valid,"Accept":"application/json","Accept-Encoding":"identity",
            "Content-Type":"application/json",
        })
        response=conn.getresponse()
        if response.status in (401,403):
            raise CaptureError("upstox_authentication_or_permission_rejected")
        if response.status==429:
            raise CaptureError("upstox_rate_limited_no_retry")
        if response.status!=200:
            raise CaptureError("upstox_non_success_status_no_retry_or_redirect")
        ctype=(response.getheader("Content-Type") or "").partition(";")[0].strip().lower()
        if ctype!="application/json" or (response.getheader("Content-Encoding") or "identity").lower()!="identity":
            raise CaptureError("upstox_response_not_uncompressed_json")
        raw=response.read(MAX_WIRE+1)
        if len(raw)>MAX_WIRE:
            raise CaptureError("provider_body_exceeds_local_bound")
        return Fetched(raw,started,utcnow())
    except CaptureError:
        raise
    except (OSError,http.client.HTTPException,ValueError):
        raise CaptureError("upstox_transport_failed_no_retry") from None
    finally:
        if conn is not None:
            conn.close()


def capture(expiry, token, *, transport=fetch, utcnow=_utcnow):
    if type(expiry) is not date or expiry < utcnow().astimezone(IST).date():
        raise CaptureError("requested_expiry_already_past")
    metadata=transport(CONTRACTS,expiry,token)
    # Fail early on malformed or out-of-scope contract metadata, before the second request.
    try:
        for row in _decoder(metadata.body,2*MAX_ROWS):
            _contract(row,expiry)
    except ValidationError:
        raise CaptureError("provider_schema_or_identity_failed") from None
    quote_response=transport(CHAIN,expiry,token)
    return normalize(expiry,metadata,quote_response,"private-live-rest-response")


def private_directory(path):
    lexical=path.expanduser()
    if ".." in lexical.parts:
        raise CaptureError("private_directory_must_not_traverse_parent_components")
    if not lexical.is_absolute():
        lexical=Path.cwd()/lexical
    for part in (lexical,*lexical.parents):
        s=part.lstat()
        reparse=getattr(s,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)
        if stat.S_ISLNK(s.st_mode) or reparse:
            raise CaptureError("private_directory_must_not_use_symlinks_or_reparse_points")
    result=lexical.resolve(strict=True)
    if not result.is_dir() or any((p/".git").exists() for p in (result,*result.parents)):
        raise CaptureError("private_directory_must_be_outside_version_control")
    if os.name=="nt" and result.drive.startswith("\\\\"):
        raise CaptureError("private_directory_must_be_local_not_unc")
    if os.name=="posix":
        status=result.stat()
        if status.st_uid!=os.geteuid() or stat.S_IMODE(status.st_mode)&0o077:
            raise CaptureError("private_directory_must_be_owner_only_mode_0700")
    return result


def package_bytes(package):
    return canonical(package.model_dump(mode="json")).encode()


def persist(package, path):
    if package.body.classification!="private-live-rest-response":
        raise CaptureError("fixture_cannot_be_saved_as_private_capture")
    body=package.body.model_dump(mode="json")
    if package.id!=digest(dict(kind=KIND,body=body)):
        raise CaptureError("normalized_snapshot_integrity_failed")
    raw=package_bytes(package)
    if len(raw)>MAX_NORMALIZED:
        raise CaptureError("normalized_snapshot_exceeds_local_bound")
    root=private_directory(path)
    target=root/f"upstox-nifty-rest-{package.body.expiry.isoformat()}-{package.id}.json"
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=root,prefix=".private-upstox-",delete=False) as stream:
            temp=Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp,target)  # Atomic publish without overwrite on supported local filesystems.
        return target
    except FileExistsError:
        raise CaptureError("normalized_snapshot_already_exists") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def inspect_file(path):
    with path.open("rb") as r:
        raw=r.read(MAX_NORMALIZED+1)
    if len(raw)>MAX_NORMALIZED:
        raise CaptureError("normalized_snapshot_exceeds_local_bound")
    try:
        item=Package.model_validate_json(raw)
    except ValidationError:
        raise CaptureError("invalid_normalized_snapshot") from None
    body=item.body.model_dump(mode="json")
    if (item.id!=digest(dict(kind=KIND,body=body)) or raw!=package_bytes(item)):
        raise CaptureError("normalized_snapshot_integrity_failed")
    return receipt(item)


def golden():
    """Synthetic representative official wire shape; intentionally no real identifier or quote."""
    expiry=date(2099,1,15)
    d=expiry.isoformat()
    root=dict(underlying_key=UNDERLYING,expiry=d)
    ids=[f"NSE_FO|9900000{i}" for i in range(1,5)]
    leg=lambda i,b,a,s:dict(instrument_key=ids[i],market_data=dict(
        bid_price=b,ask_price=a,bid_qty=s,ask_qty=s,ltp=a,volume=180,oi=200,prev_oi=190,
    ))
    master=[dict(**root,exchange="NSE",segment="NSE_FO",instrument_key=key,
                 exchange_token=key.split("|")[-1],tick_size=5,lot_size=65,minimum_lot=65,
                 freeze_quantity=1800,instrument_type=("CE","PE")[i%2],weekly=True,
                 strike_price=25000+50*(i//2)) for i,key in enumerate(ids)]
    books=[dict(**root,strike_price=25000,underlying_spot_price=25055.3,
                call_options=leg(0,100.05,101.20,130),put_options=leg(1,58.,57.05,65)),
           dict(**root,strike_price=25050,underlying_spot_price=25055.35,
                call_options=leg(2,0.,0.,0),put_options=None)]
    stamp=datetime(2099,1,10,5,tzinfo=timezone.utc)
    raw=lambda records:canonical(dict(status="success",data=records)).encode()
    return expiry,Fetched(raw(master),stamp,stamp+timedelta(seconds=1)),Fetched(
        raw(books),stamp+timedelta(seconds=2),stamp+timedelta(seconds=3))


def _local_token():
    token=os.environ.get(TOKEN_ENV)
    if token is None:
        if not sys.stdin.isatty() or not sys.stderr.isatty():
            raise CaptureError("supply_local_read_only_analytics_token_in_owner_terminal")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error",getpass.GetPassWarning)
                token=getpass.getpass("Upstox read-only Analytics Token (hidden): ")
        except (getpass.GetPassWarning,EOFError,OSError):
            raise CaptureError("secure_hidden_token_prompt_unavailable") from None
    return _validated_token(token)


def main():
    import argparse
    import re

    class PrivateParser(argparse.ArgumentParser):
        def error(self,message):
            code=message if re.fullmatch(r"[a-z]+(?:_[a-z0-9]+)+",message) else "invalid_private_cli_arguments"
            self.exit(2,"Upstox private capture refused: "+code+"\n")

    parser=PrivateParser(description=__doc__)
    commands=parser.add_subparsers(dest="mode",required=True)
    commands.add_parser("fixture",help="Print only a redacted synthetic golden receipt; no network.")
    check=commands.add_parser("check",help="Print a redacted receipt from an existing normalized artifact.")
    check.add_argument("--file",type=Path,required=True)
    live=commands.add_parser("capture",help="One explicit authenticated private read; network on owner launch only.")
    live.add_argument("--expiry",required=True)
    live.add_argument("--private-dir",type=Path,required=True)
    live.add_argument("--confirm-owner-private",action="store_true",required=True,
                      help="Confirm own private use and an existing non-synced owner-local directory. "
                           "On Windows use an owner-only NTFS ACL; ACLs are not checked by this CLI.")
    args=parser.parse_args()
    try:
        if args.mode=="fixture":
            result=receipt(normalize(*golden(),"synthetic-golden"))
        elif args.mode=="check":
            result=inspect_file(args.file)
        else:
            expiry=exact_date(args.expiry)
            if expiry < _utcnow().astimezone(IST).date():
                raise CaptureError("requested_expiry_already_past")
            root=private_directory(args.private_dir)
            item=capture(expiry,_local_token())
            persist(item,root)
            result=receipt(item)
    except CaptureError as e:
        parser.error(str(e))
    except (ValidationError,OSError):
        parser.error("private_storage_or_schema_failed")
    print(canonical(result))


if __name__=="__main__":
    main()
