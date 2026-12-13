"""Audit the fixed NSE momentum cohort against its September–December 2026 exchange records."""
import argparse
import csv
from decimal import Decimal
from io import BytesIO, TextIOWrapper, StringIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from pypdf import PdfReader
from capture import EXTENDED_SESSION, LAST_SESSION, SOURCES, calendar, daily_sources, stored_bytes

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "apps/engine"))
from data.fyers_archive import HistoryReference, archive_store
from data.nse_bhavcopy import cash_report, compare_archive
from evidence.storage import atomic_json, digest
from paper.models import utc
from scripts.fyers_daily_feed import IST, Reference


def trading_hours(day):
    return ("14:20" if day == "2026-11-08" else "09:15",
            "15:30" if day < "2026-08-03" else "15:35" if day < "2026-12-07" else "15:45")


SPECIAL_PAYOUT = {"2026-11-06": "15:30", "2026-11-08": "21:00"}


def check_paper_reference(reference, sessions, instruments, events, through=LAST_SESSION):
    """Compare this dated cohort's reference to verified elapsed sessions only."""
    errors = []
    expected = {row["date"].isoformat(): row for row in sessions if row["date"] <= through}
    selected = set(reference.instruments)
    if any(reference.instruments[s] != instruments.get(s) for s in selected):
        errors.append("Instrument ISIN differs from the verified cash series")
    etf = "NIFTYBEES.NS"
    if etf in selected and len(selected) > 1:
        errors.append("The ETF and auction stocks have different closes under this daily session contract")
    supplied = {s.date: s for s in reference.sessions}
    if len(supplied) != len(reference.sessions):
        errors.append("Duplicate session in proposed reference")
    first, last = min(expected), max(expected)
    if {d for d in supplied if first <= d <= last} != expected.keys():
        errors.append("Reference must cover every audited market date and exclude non-trading dates")
    for day in sorted(expected.keys() & supplied.keys()):
        session = supplied[day]
        opened, closed, settled = (utc(v).astimezone(IST) for v in (session.open, session.close, session.settlement))
        open_time, close_time = trading_hours(day)
        if selected == {etf}:
            close_time = "15:30"
        if (opened.isoformat() != f"{day}T{open_time}:00+05:30" or
                closed.isoformat() != f"{day}T{close_time}:00+05:30"):
            errors.append(f"{day} requires {open_time}–{close_time} IST for the selected group")
        if settled.date() != expected[day]["settlement"]:
            errors.append(f"Incorrect clearing date for {day}")
        lower_bound = SPECIAL_PAYOUT.get(day)
        if lower_bound and settled.strftime("%H:%M") < lower_bound:
            errors.append(f"{day} permits funds before the {lower_bound} IST scheduled payout")
    actual = []
    for action in reference.actions:
        local = utc(action.effective_at).astimezone(IST)
        if first <= str(local.date()) <= last:
            actual.append((action.symbol, str(local.date()), action.kind, str(Decimal(str(action.amount)).normalize())))
            target = supplied.get(str(local.date()))
            if target is None or utc(target.open) != utc(action.effective_at):
                errors.append(f"{action.symbol} entitlement differs from the ex-session open")
            if action.symbol == "ASIANPAINT.NS" and action.pay_at and utc(action.pay_at).astimezone(IST).date().isoformat() < "2026-11-13":
                errors.append("Asian Paints dividend credited before the issuer's payment window")
    verified = [(e["symbol"], e["ex_date"], "dividend", "5.75") for e in events if e["symbol"] in selected]
    if sorted(verified) != sorted(actual):
        errors.append("Corporate actions differ from the exchange and issuer records")
    return dict(first_session=first, last_session=last, dates_checked=len(expected.keys() & supplied.keys()),
                errors=errors, scope="Historical identity, calendar, close convention, disclosed payout bounds and ex-events only.")


def read_rows(raw, member, encoding="utf-8-sig"):
    with ZipFile(BytesIO(raw)) as archive:
        if archive.namelist().count(member) != 1:
            raise ValueError(f"Missing or ambiguous archive member {member}")
        with archive.open(member) as file, TextIOWrapper(file, encoding=encoding) as stream:
            yield from csv.DictReader(stream)


def master(csv_bytes, json_bytes, symbols):
    lookup = {"NSE:" + s.removesuffix(".NS") + "-EQ": s for s in symbols}
    detail = json.loads(json_bytes)
    found = {}
    for row in csv.reader(StringIO(csv_bytes.decode("utf-8-sig"))):
        if row[9] not in lookup:
            continue
        symbol = lookup[row[9]]
        info = detail[row[9]]
        if (symbol in found or info["symTicker"] != row[9] or info["isin"] != row[5]
                or str(info["exToken"]) != row[12] or info["exchangeName"] != "NSE"
                or info["exSeries"] != "EQ" or info["currencyCode"] != "INR"
                or row[7] != str(LAST_SESSION) or info["lastUpdate"] != row[7]):
            raise ValueError(f"FYERS security files disagree with the capture date or identity of {symbol}")
        found[symbol] = dict(isin=row[5], token=row[12], cash_session=row[6],
                             cas_flag=info.get("isCasEligible"), has_futures=info["has_futures"])
    if set(found) != set(symbols):
        raise ValueError("Incomplete FYERS security files")
    return found


def press_checks(raw, day, cash, actions, benchmark):
    seen, indicators = set(), set()
    fields = ("OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "NET_TRDQTY")
    for row in read_rows(raw, f"pd{day:%d%m%Y}.csv", "latin-1"):
        symbol = row["SYMBOL"] + ".NS"
        if symbol not in cash or (row["SERIES"], row["MKT"]) != ("EQ", "N"):
            continue
        if symbol in seen or tuple(Decimal(row[k]) for k in fields) != cash[symbol][0]:
            raise ValueError(f"NSE press and final OHLCV disagree for {symbol} on {day}")
        seen.add(symbol)
        if row["CORP_IND"].strip():
            indicators.add(symbol)
    if seen != set(cash):
        raise ValueError(f"Press file missing instruments on {day}")
    etfs = [r for r in read_rows(raw, f"etf{day:%d%m%Y}.csv", "latin-1")
            if r["SYMBOL"] + ".NS" == benchmark and (r["SERIES"], r["MARKET"]) == ("EQ", "N")]
    if len(etfs) != 1 or etfs[0]["UNDERLYING"].strip() != "NIFTY 50":
        raise ValueError(f"Missing or changed benchmark ETF on {day}")
    for row in read_rows(raw, f"bc{day:%d%m%Y}.csv", "latin-1"):
        symbol = row["SYMBOL"] + ".NS"
        if symbol in cash and row["SERIES"] == "EQ":
            key = (symbol, row["EX_DT"], row["RECORD_DT"], row["PURPOSE"])
            actions.setdefault(key, []).append(str(day))
    return indicators


def verify_extension(extension, scheduled, original, through):
    if through != EXTENDED_SESSION or through not in {s["date"] for s in scheduled}:
        raise ValueError("Unsupported audit cutoff")
    later = [s for s in scheduled if s["date"] > LAST_SESSION]
    routes = daily_sources(later, through)
    pinned = json.loads((HERE / f"result-{through}.json").read_bytes())["extension_receipts"]
    if extension.keys() != routes.keys() or extension.keys() != pinned.keys() or extension.keys() & original.keys():
        raise ValueError("Incomplete or overlapping extension")
    for name, receipt in extension.items():
        if (receipt["url"] not in routes[name] or
                any(receipt[field] != pinned[name][field] for field in ("size", "sha256"))):
            raise ValueError(f"Exchange report differs from pinned extension: {name}")


def audit(directory, output, fyers_id=None, paper_path=None, *, through=LAST_SESSION):
    protocol = json.loads((HERE.parent / "nse-momentum/protocol.json").read_bytes())
    receipts = json.loads((directory / "receipts.json").read_bytes())
    materials = {name: stored_bytes(directory, name, receipts[name], SOURCES) for name in SOURCES}
    passages = {
        "initial_cas_faq": ["3:15 pm to 3:35 pm"],
        "cas_faq": ["Confirmation Period 03:40 pm -03:45 pm", "continue till 3: 30 pm in equity"],
        "CMTR77754": ["effective in LIVE from December 07, 2026"],
        "CMTR76941": ["14:20", "Confirmation Period 15:30 15:35"],
        "CMPT77037": ["10.30 hrs 15.30 hrs 2026210", "16.30 hrs 21.00 hrs 2026211"],
    }
    for name, phrases in passages.items():
        notice = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(BytesIO(materials[name])).pages)
        if any(phrase not in notice for phrase in phrases):
            raise ValueError(f"Trading or clearing notice {name} differs from the reviewed rules")
    scheduled = calendar(directory, receipts)
    daily = json.loads((directory / "daily-receipts.json").read_bytes())
    if through != LAST_SESSION:
        extension = json.loads((directory / f"extension-{through}.json").read_bytes())
        verify_extension(extension, scheduled, daily, through)
        daily.update(extension)
        output = output / str(through)
    routes = daily_sources(scheduled, through)
    if daily.keys() != routes.keys():
        raise ValueError("Incomplete or unexpected set of daily exchange files")
    def data(name):
        return stored_bytes(directory, name, daily[name], routes)

    formation = protocol["selection_isins_as_of_formation"]
    benchmark = protocol["benchmark"]
    meta = master(materials["fyers_master"], materials["fyers_json"], [*formation, benchmark])
    ids = {s: m["isin"] for s, m in meta.items()}
    if len(set(ids.values())) != len(ids):
        raise ValueError("Duplicate instrument identity")
    prices, actions, corp_flags = {}, {}, {}
    different_last, future_confirmations = 0, 0
    for session in scheduled:
        day = session["date"]
        if day > through:
            break
        raw = materials["exchange_close"] if day == LAST_SESSION else data(f"close-{day}")
        cash = cash_report(raw, day, ids)
        if any(row[2] != meta[s]["token"] for s, row in cash.items()):
            raise ValueError(f"Exchange instrument token changed on {day}")
        different_last += sum(v[0][3] != v[1] for v in cash.values())
        prices[str(day)] = cash
        flags = press_checks(data(f"press-{day}"), day, cash, actions, benchmark)
        if flags:
            corp_flags[str(day)] = sorted(flags)
        futures = set()
        for row in read_rows(data(f"derivatives-{day}"), f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv"):
            if row["FinInstrmTp"] == "STF" and row["TckrSymb"] + ".NS" in ids:
                if (row["TradDt"], row["Src"], row["Sgmt"]) != (str(day), "NSE", "FO"):
                    raise ValueError(f"Unexpected futures identity on {day}")
                futures.add(row["TckrSymb"] + ".NS")
        if futures != set(formation):
            raise ValueError(f"Stock futures coverage differs from the fixed cohort on {day}")
        future_confirmations += len(futures)
    if (any(meta[s]["cas_flag"] is not True for s in formation) or meta[benchmark]["cas_flag"] is True
            or meta[benchmark]["has_futures"]):
        raise ValueError("Unexpected FYERS closing-auction classifications on December 7")
    events = [dict(symbol=k[0], ex_date=k[1], record_date=k[2], purpose=k[3], exchange_report_dates=days)
              for k, days in sorted(actions.items())]
    filing = " ".join(PdfReader(BytesIO(materials["asian_paints_filing"])).pages[0].extract_text().split())
    if ("Payment of interim dividend of Rs. 5.75" not in filing or "on or after Friday, 13th November 2026" not in filing
            or set(actions) != {("ASIANPAINT.NS", "2026-11-04", "2026-11-04", "INTDIV - RS 5.75 PER SH")}
            or corp_flags != {"2026-11-04": ["ASIANPAINT.NS"]}):
        raise ValueError("Issuer filing and ex-dividend notices require review")

    history = HistoryReference(instruments=ids, sessions=list(prices),
        calendar_source="NSE Clearing normal T+1 schedule, corroborated by daily cash and derivatives final reports.",
        instrument_source="FYERS dated December 7 symbol masters and each session's NSE EQ ISIN and token.",
        selection_note=protocol["selection"] + " NIFTYBEES.NS is the benchmark.",
        adjustment_note="Authenticated FYERS OHLCV requires field-level comparison with the NSE final report.")
    baseline = dict(format="nse-cm-udiff-final-v1", reports={
        day: (receipts["exchange_close"] if day == str(LAST_SESSION) else daily[f"close-{day}"])["sha256"]
        for day in prices})
    baseline_id = digest(baseline)
    atomic_json(directory / baseline_id, baseline)
    summary = dict(first_session=next(iter(prices)), last_session=str(through),
        observed_sessions=len(prices), scheduled_sessions=len(scheduled), instruments=meta,
        changed_since_formation={s: dict(formation=old, current=ids[s]) for s, old in formation.items() if ids[s] != old},
        exchange_bars=len(prices)*len(ids), matching_exchange_fields=len(prices)*len(ids)*5,
        official_close_different_from_last=different_last, stock_futures_confirmations=future_confirmations,
        corporate_actions=events, press_corporate_indicators=corp_flags,
        dividend_payment_qualification="Asian Paints stated on or after November 13. Actual payment time unverified.",
        calendar=[dict(date=str(s["date"]), settlement=str(s["settlement"]), number=s["number"], source=s["source"])
                  for s in scheduled],
        source_receipts={**receipts, **daily}, history_reference_sha256=digest(history.model_dump(mode="json")),
        raw_price_baseline_sha256=baseline_id,
        price_comparison="No authenticated FYERS archive supplied", forward_observations=0)
    if fyers_id:
        summary["price_comparison"] = dict(archive_id=fyers_id, **compare_archive(
            archive_store().get(fyers_id, "fyers_history"), ids, prices))
    if paper_path:
        summary["paper_reference_check"] = check_paper_reference(
            Reference.model_validate_json(paper_path.read_bytes()), scheduled, ids, events, through)
        summary["paper_reference_check"]["input_sha256"] = digest(paper_path.read_bytes())
    atomic_json(output / "history-reference.json", history.model_dump(mode="json"))
    result_path = output / f"audit-{digest(summary)}.json" if fyers_id or paper_path else output / "audit.json"
    atomic_json(result_path, summary)
    print(f"Audit saved to {result_path}")
    return summary


def release_summary(result, destination):
    days = {s["date"]: s for s in result["calendar"]}
    examples = []
    extended = result["last_session"] == str(EXTENDED_SESSION)
    selected = (sorted((day for day in days if day <= result["last_session"]), reverse=True)
                if extended else ["2026-12-07", "2026-11-08", "2026-11-06"])
    for day in selected:
        opened, closed = trading_hours(day)
        examples.append(dict(**days[day], open_ist=opened, auction_close_ist=closed, etf_close_ist="15:30",
                             scheduled_payout_ist=SPECIAL_PAYOUT.get(day)))
    summary = {k: result[k] for k in ("first_session", "last_session", "observed_sessions", "scheduled_sessions",
        "exchange_bars", "matching_exchange_fields", "official_close_different_from_last", "changed_since_formation",
        "stock_futures_confirmations", "corporate_actions", "history_reference_sha256", "raw_price_baseline_sha256")}
    summary.update(sessions=examples, source_count=len(result["source_receipts"]),
                   source_receipts_sha256=digest(result["source_receipts"]),
                   sources={k: result["source_receipts"][k]["url"] for k in (
                       "CMPT77037", "CMPT77281", "CMTR76941", "CMTR77754", "cas_faq", "asian_paints_filing")},
                   price_comparison=result["price_comparison"])
    if extended:
        for row in examples:
            source = row["source"]
            summary["sources"][source] = result["source_receipts"][source]["url"]
            row["schedule_url"] = summary["sources"][source]
        summary["extension_receipts"] = {name:r for name,r in result["source_receipts"].items()
                                         if name.startswith(("close-", "derivatives-", "press-")) and name[-10:] > str(LAST_SESSION)}
    destination.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extend", action="store_true")
    parser.add_argument("--fyers-archive", help="Immutable ID from the FES FYERS historical capture")
    parser.add_argument("--paper-reference", type=Path, help="Audit a candidate daily paper reference over this historical slice")
    parser.add_argument("--release-summary", type=Path, help="Write the public summary used by Research evidence")
    args = parser.parse_args()
    if args.release_summary and (args.fyers_archive or args.paper_reference):
        parser.error("The release summary describes the public exchange-only study")
    result = audit(args.directory, args.output, args.fyers_archive, args.paper_reference,
                   through=EXTENDED_SESSION if args.extend else LAST_SESSION)
    if args.release_summary:
        release_summary(result, args.release_summary)
    print(f'{result["observed_sessions"]} sessions, {result["exchange_bars"]} EQ observations, '
          f'{result["matching_exchange_fields"]} matching fields across NSE reports.')
    if args.fyers_archive and result["price_comparison"]["mismatch_count"]:
        raise SystemExit("FYERS OHLCV differs from the exchange. See the saved audit.")
    if args.paper_reference and result["paper_reference_check"]["errors"]:
        raise SystemExit("Paper reference differs from the exchange. See the saved audit.")
