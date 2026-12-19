"""Dated report controls. No raw exchange rows in this test suite."""
import csv
from datetime import date, datetime, timedelta, timezone
from io import BytesIO, StringIO
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

import flagship_api
from data.nse_fo import HEADER, Coverage, read_report, report_name
from data import nse_identities as ids
from evidence.storage import canonical, digest
from monument import coverage, receipts

DAY = date(2026, 9, 1)
STAMP = datetime(2026, 12, 13, tzinfo=timezone.utc)


def fixture(changes=None, filename=None, day=DAY):
    # Explicitly artificial instrument terms and quantities.
    rows = []
    for i, side in enumerate(("CE", "PE", "CE", "")):
        rows.append(dict(TradDt=str(day), BizDt=str(day), Sgmt="FO", Src="NSE", SsnId="F1",
                         TckrSymb="NIFTY", FinInstrmTp="IDO" if side else "IDF", FinInstrmId=i+1,
                         XpryDt="2026-09-30", FininstrmActlXpryDt="2026-09-30",
                         OptnTp=side, StrkPric=("101" if i == 2 else "100") if side else "",
                         NewBrdLotQty=7, OpnIntrst=3, ChngInOpnIntrst=-1, TtlTradgVol=int(i != 2),
                         OpnPric=5 if i != 2 else 0, HghPric=6, LwPric=4, ClsPric=5, UndrlygPric=100))
    rows[0].update(changes or {})
    raw = StringIO()
    writer = csv.DictWriter(raw, fieldnames=HEADER)
    writer.writeheader()
    writer.writerows(rows)
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(filename or report_name(day), raw.getvalue())
    return data.getvalue()


def test_dated_ids_one_sided_and_inactive():
    report, mapping = read_report(fixture(), DAY, STAMP)
    assert mapping[1] == ("2026-09-30", "100", "CE", 7)
    e, = report.expiries
    assert (e.calls, e.puts, e.pairs, e.one_sided, e.zero_volume) == (2, 1, 1, 1, 1)
    assert report.futures == (date(2026, 9, 30),)
    revision, _ = read_report(fixture(dict(NewBrdLotQty=8)), DAY, STAMP)
    assert revision.identity_map != report.identity_map
    with pytest.raises(ValueError):
        read_report(fixture(filename="other.csv"), DAY, STAMP)
    with pytest.raises(ValueError):
        read_report(fixture(), DAY, STAMP.replace(year=2025))


@pytest.mark.parametrize("changes", [
    dict(TradDt="2026-09-02"), dict(BizDt="2026-09-02"), dict(Sgmt="CM"), dict(Src="TEST"),
    dict(SsnId="F2"), dict(XpryDt="2026-10-01"), dict(FinInstrmId=2), dict(StrkPric="101.00"),
    dict(XpryDt="2026-08-31", FininstrmActlXpryDt="2026-08-31"), dict(OptnTp="XX"),
    dict(OpnIntrst=-1), dict(ChngInOpnIntrst=4), dict(TtlTradgVol="0.1"), dict(NewBrdLotQty=0),
    dict(UndrlygPric="101"), dict(HghPric="4"), dict(ClsPric="NaN"), dict(StrkPric="0"),
    dict(FinInstrmTp="STO"), dict(LwPric="0"), dict(OpnPric="10"), dict(FinInstrmId=""),
])
def test_reject_invalid_rows(changes):
    with pytest.raises(ValueError):
        read_report(fixture(changes), DAY, STAMP)


def test_frozen_receipt_boundaries_and_retrospective_counts():
    audit = coverage.load()
    assert len(audit.reports) == 91
    assert (audit.futures, audit.options) == (273, 169528)
    assert (audit.distinct_tokens, audit.reused_tokens) == (6200, 409)
    assert (audit.one_sided, audit.zero_volume) == (2128, 69657)
    assert sum(e.pairs for r in audit.reports for e in r.expiries) == 83700
    assert all(len(r.futures) == 3 and len(r.expiries) == 18 for r in audit.reports)
    oldest = min(r.received for r in audit.reports)
    assert not audit.as_of(oldest - timedelta(microseconds=1))
    assert set(r.archive for r in audit.as_of(oldest)) == {r.archive for r in audit.reports if r.received == oldest}
    assert all(r.session.month != 8 for r in audit.as_of(STAMP.replace(day=12, hour=23)))
    assert audit.as_of(max(r.received for r in audit.reports)) == audit.reports
    with pytest.raises(ValueError):
        audit.as_of(STAMP.replace(tzinfo=None))


def test_coverage_api_no_submission_or_raw_data(tmp_path, monkeypatch):
    monkeypatch.setenv("Q_ENGINE_TOKEN", "private")
    client = TestClient(flagship_api.app)
    path = "/api/research/monument/coverage"
    assert client.get(path).status_code == 403
    client.headers["x-q-engine-token"] = "private"
    assert client.post(path, json={}).status_code == 405
    response = client.get(path)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == coverage.load().model_dump(mode="json")
    assert b"ClsPric" not in response.content and b"private" not in response.content
    other = tmp_path / "coverage.json"
    monkeypatch.setattr(coverage, "FILE", other)
    assert client.get(path).status_code == 503
    other.write_bytes(b"{}")
    assert client.get(path).status_code == 409


def test_exact_dated_resolution_and_no_future_effect(tmp_path):
    other = DAY + timedelta(days=1)
    early = STAMP - timedelta(microseconds=1)
    files = [fixture(), fixture(dict(NewBrdLotQty=8), day=other)]
    first, first_map = read_report(files[0], DAY, STAMP)
    second, second_map = read_report(files[1], other, early)
    release = Coverage(parser_sha256="0"*64, receipt_set="1"*64, reports=(first, second),
                       distinct_tokens=4, reused_tokens=1, options=6, futures=2, zero_volume=2, one_sided=2)
    timeline = ids.build(release, lambda r: first_map if r.session == DAY else second_map)
    assert timeline.as_of(early - timedelta(microseconds=1)) is None
    prefix = timeline.as_of(early)
    assert prefix.sessions == 1 and prefix.reused_tokens == 0 and prefix.prefix == ids.prefix([second])
    assert timeline.as_of(STAMP).reused_tokens == 1 and timeline.as_of(STAMP).distinct_terms == 5
    # An unknown report cannot leak via a missing file error or the next session's token.
    with pytest.raises(LookupError):
        ids.resolve(tmp_path, release, DAY, 1, early)
    with pytest.raises(ValueError):
        timeline.as_of(early.replace(tzinfo=None))
    for item, raw in zip(release.reports, files):
        (tmp_path/item.archive).write_bytes(raw)
    before = ids.resolve(tmp_path, release, other, 1, early)
    after = ids.resolve(tmp_path, release, DAY, 1, STAMP)
    assert before.lot == 8 and after.lot == 7
    assert before.terms_id() != after.terms_id() and before.version_id() != after.version_id()
    future = ids.resolve(tmp_path, release, DAY, 4, STAMP)
    again = ids.resolve(tmp_path, release, other, 4, STAMP)
    assert future.terms_id() == again.terms_id() and future.version_id() != again.version_id()
    assert future.side is None and future.strike is None and future.kind == "IDF"
    with pytest.raises(LookupError):
        ids.resolve(tmp_path, release, DAY, 8, STAMP)
    with pytest.raises(ValueError):
        ids.resolve(tmp_path, release, DAY, True, STAMP)
    (tmp_path/first.archive).write_bytes(b"substituted")
    assert before == ids.resolve(tmp_path, release, other, 1, early)
    with pytest.raises(ValueError):
        ids.resolve(tmp_path, release, DAY, 1, STAMP)
    with pytest.raises(ValueError):
        ids.build(release, lambda r: first_map)


def test_simultaneous_receipts_and_reverse_mapping():
    other = DAY + timedelta(days=1)
    one, a = read_report(fixture(), DAY, STAMP)
    two, b = read_report(fixture(dict(FinInstrmId=55), day=other), other, STAMP)
    release = Coverage(parser_sha256="0"*64, receipt_set="1"*64, reports=(one, two),
                       distinct_tokens=5, reused_tokens=0, options=6, futures=2, zero_volume=2, one_sided=2)
    timeline = ids.build(release, lambda r: a if r.session == DAY else b)
    point, = timeline.points
    assert (point.sessions, point.distinct_terms, point.distinct_tokens, point.multiple_ids) == (2,4,5,1)
    assert timeline.as_of(STAMP - timedelta(microseconds=1)) is None


def test_released_as_of_all_91_utc_boundaries():
    timeline = receipts.load()
    release = coverage.load()
    assert len(timeline.points) == 91
    previous = None
    for p in timeline.points:
        assert timeline.as_of(p.through - timedelta(microseconds=1)) == previous
        assert timeline.as_of(p.through) == p
        visible = release.as_of(p.through)
        assert len(visible) == p.sessions and ids.prefix(visible) == p.prefix
        assert sum(len(r.futures) for r in visible) == p.futures
        assert sum(e.calls + e.puts for r in visible for e in r.expiries) == p.options
        previous = p
    assert timeline.points[7].reused_tokens == 0 and timeline.points[8].reused_tokens == 34
    cutoff = datetime.fromisoformat("2026-12-12T23:59:59Z")
    window = receipts.as_of(cutoff)
    assert window.body.totals.sessions == 70 and window.body.totals.reused_tokens == 314
    assert all(r.session.month != 8 for r in window.body.reports)
    assert timeline.points[-1].distinct_terms == 6609 and timeline.points[-1].multiple_ids == 0
    assert timeline.points[-1].reused_tokens == 409


def test_export_api_earliest_receipt_and_tampering(tmp_path, monkeypatch):
    monkeypatch.setenv("Q_ENGINE_TOKEN", "private")
    client = TestClient(flagship_api.app)
    path = "/api/research/monument/coverage/"
    assert client.get(path+"receipts").status_code == 403
    client.headers["x-q-engine-token"] = "private"
    r = client.get(path+"receipts")
    assert r.status_code == 200 and digest(r.json()) == receipts.EXPECTED
    assert "token" not in r.json()["points"][0]
    url = path+"as-of/"
    first = "2026-12-08T03:40:33.206674Z"
    for bad in ["2026-02-30T12:01:00Z", first[:-1], first[:-1]+"0Z", "123"]:
        assert client.get(url+bad).status_code == 422
    empty = client.get(url+"2026-12-08T03:40:33.206673Z").json()["body"]
    assert empty["totals"] is None and empty["reports"] == []
    file = client.get(url+first)
    assert file.status_code == 200 and file.headers["cache-control"] == "no-store"
    assert "attachment" in file.headers["content-disposition"]
    package = receipts.replay(file.content)
    assert package.body.totals.sessions == 1 and package.body.totals.reused_tokens == 0
    assert package.body.reports[0].session == date(2026,9,2)
    assert not any(s in file.text for s in ("2026-08-", "FinInstrmId", "ClsPric", "private", "nonce"))
    altered = file.json()
    altered["body"]["totals"]["reused_tokens"] += 1
    altered["id"] = digest(altered["body"])
    with pytest.raises(ValueError):
        receipts.replay(canonical(altered).encode())
    with pytest.raises(ValueError):
        receipts.replay(file.content + b" ")
    temporary = tmp_path/"receipt-release.json"
    monkeypatch.setattr(receipts, "FILE", temporary)
    assert client.get(path+"receipts").status_code == 503
    temporary.write_bytes(b"{}")
    assert client.get(url+first).status_code == 409
