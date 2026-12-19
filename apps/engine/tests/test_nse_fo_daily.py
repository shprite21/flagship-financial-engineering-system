from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from data import nse_fo_daily as daily
from evidence.storage import canonical, digest


def write_fixture(root, session=daily.FIXTURE_DAY, kind="zip"):
    raw, receipt = daily.fixture_files(session, file_kind=kind)
    file = root / f"{session}.{kind}"
    file.write_bytes(raw)
    return file, receipt


@pytest.mark.parametrize("kind", ["zip", "csv"])
def test_retains_traded_marks_static_terms_and_untraded_settlement_separately(tmp_path, kind):
    file, receipt = write_fixture(tmp_path, kind=kind)
    result = daily.inspect_archive(file, receipt)
    assert result.archive == receipt.archive and result.publication is None and not result.shared_export
    assert result.classification == "synthetic-fixture" and result.execution == "disabled"
    ce, pe, future, no_trade = result.rows
    assert (ce.token, ce.strike_paise, ce.lot, ce.close_paise, ce.last_paise, ce.volume) == (
        101, 2_500_000, 65, 10_005, 10_000, 35
    )
    assert pe.oi_change == -3 and future.kind == "IDF" and future.side is None
    assert no_trade.volume == 0 and no_trade.close_paise == 100 and no_trade.last_paise is None
    assert no_trade.settlement_paise == 0
    package = daily.export_archive(result)
    assert daily.checked_export(package) == daily.replay_export(package, file, receipt) == result


def test_equal_terms_across_days_never_reuse_dated_version(tmp_path):
    file1, r1 = write_fixture(tmp_path)
    file2, r2 = write_fixture(tmp_path, daily.FIXTURE_DAY + timedelta(days=1))
    a, b = daily.inspect_archive(file1, r1), daily.inspect_archive(file2, r2)
    assert a.rows[0].contract_id == b.rows[0].contract_id
    assert a.rows[0].instrument_version != b.rows[0].instrument_version
    assert a.archive != b.archive and a.receipt != b.receipt and a.session != b.session


def private_simulation_record(root, *, csv_bytes=None, rights_changes=None):
    """Rights-branch test only. All numeric inputs and supposed approval are artificial."""
    file, fake = write_fixture(root, kind="csv")
    if csv_bytes is not None:
        file.write_bytes(csv_bytes)
    raw = file.read_bytes()
    now = datetime.now(timezone.utc)
    acquired = min(fake.received, now - timedelta(minutes=1))
    grants_until = now + timedelta(days=1)
    attrs = dict(
        version=1, product="NSE-FO-UDIFF-FINAL", source="nse-written-agreement",
        agreement_sha256="a" * 64, reviewed_utc=acquired, use_from_utc=acquired - timedelta(days=1),
        use_until_utc=grants_until, retain_until_utc=grants_until, first_session=fake.session,
        last_session=fake.session, purposes=("retrospective-research",), private_local_retention=True,
        private_local_normalization=True, share_or_redistribute=False,
    )
    attrs.update(rights_changes or {})
    review = daily.RightsRecord(**attrs)
    rights_path = root / "reviewed-rights.json"
    rights_path.write_text(canonical(review.model_dump(mode="json")), encoding="utf-8")
    receipt = daily.Receipt(
        classification="private-retrospective", session=fake.session, received=acquired,
        archive=digest(raw), archive_bytes=len(raw), file_kind="csv", rights=review.id(),
    )
    return file, receipt, rights_path, {"approved_rights_id": review.id(), "as_of": now}


def test_written_scope_required_before_opening_raw_and_limits_use(private_nse_tmp_path):
    file, receipt, rights, approval = private_simulation_record(private_nse_tmp_path)
    with pytest.raises(daily.ImportDenied, match="written_use_retention_pin_required"):
        daily.inspect_archive(private_nse_tmp_path / "missing.csv", receipt)
    with pytest.raises(daily.ImportDenied, match="authorized_bounds"):
        daily.inspect_archive(private_nse_tmp_path / "missing.csv", receipt, rights,
                              **dict(approval, approved_rights_id="9" * 64))
    with pytest.raises(daily.ImportDenied, match="authorized_bounds"):
        daily.inspect_archive(private_nse_tmp_path / "missing.csv", receipt, rights,
                              **dict(approval, as_of=receipt.received - timedelta(microseconds=1)))
    result = daily.inspect_archive(file, receipt, rights, **approval)
    assert result.allowed_purposes == ("retrospective-research",)
    assert result.rights == approval["approved_rights_id"]
    raw = daily.export_archive(result)
    assert daily.replay_export(raw, file, receipt, rights, **approval) == result
    altered = result.model_copy(update={"allowed_purposes": ("retrospective-backtest", "retrospective-research")})
    # A self-rehashed package is not evidence that the expanded purpose was authorized.
    assert "retrospective-backtest" in daily.checked_export(daily.export_archive(altered)).allowed_purposes
    with pytest.raises(daily.ImportDenied, match="differs_from_source"):
        daily.replay_export(daily.export_archive(altered), file, receipt, rights, **approval)


def test_repository_paths_still_blocked_for_private_import(private_nse_tmp_path):
    _, receipt, rights, approval = private_simulation_record(private_nse_tmp_path)
    embedded = daily.CHECKOUT / "outputs" / "no-file-needed.csv"
    with pytest.raises(daily.ImportDenied, match="private_files_must_stay_outside_project_checkout"):
        daily.inspect_archive(embedded, receipt, rights, **approval)
    with pytest.raises(daily.ImportDenied, match="private_files_must_stay_outside_project_checkout"):
        daily.inspect_archive(private_nse_tmp_path / "missing.csv", receipt, embedded, **approval)


def test_expired_retention_stops_even_a_request_for_an_earlier_cutoff(private_nse_tmp_path):
    file, receipt, review, approval = private_simulation_record(
        private_nse_tmp_path, rights_changes={"retain_until_utc": datetime.now(timezone.utc) - timedelta(seconds=20)}
    )
    with pytest.raises(daily.ImportDenied, match="authorized_bounds"):
        daily.inspect_archive(file, receipt, review, **dict(approval, as_of=receipt.received))


@pytest.mark.parametrize("edit, reason", [
    (lambda raw: raw.replace(b",95.00,110.00,", b",95.001,110.00,"), "sub_paise"),
    (lambda raw: raw.replace(b",95.00,110.00,", b",120.00,110.00,"), "invalid_udiff"),
    (lambda raw: raw.replace(b"FO,NSE,IDO,101", b"CM,NSE,IDO,101"), "session_source_or_scope"),
    (lambda raw: raw.replace(b",NIFTY,", b",NIFTYNEXT50,"), "invalid_udiff"),
    (lambda raw: raw + raw.splitlines()[1] + b"\n", "invalid_udiff"),
    (lambda raw: raw.replace(b"FinInstrmId", b"FinInstrmXx"), "unsupported_udiff_header"),
])
def test_rejects_bad_fields_header_days_and_duplicate_contracts(private_nse_tmp_path, edit, reason):
    fixture, _ = daily.fixture_files(file_kind="csv")
    file, receipt, rights, approval = private_simulation_record(private_nse_tmp_path, csv_bytes=edit(fixture))
    with pytest.raises(daily.ImportDenied, match=reason):
        daily.inspect_archive(file, receipt, rights, **approval)


def test_raw_archive_cannot_be_relabelled_synthetic_or_modified_after_receipt(tmp_path):
    file, receipt = write_fixture(tmp_path, kind="csv")
    data = file.read_bytes().replace(b"95.00", b"95.02")
    file.write_bytes(data)
    with pytest.raises(daily.ImportDenied, match="archive_receipt_size_or_digest_mismatch"):
        daily.inspect_archive(file, receipt)
    with pytest.raises(daily.ImportDenied, match="not_the_exact_synthetic_fixture"):
        daily.inspect_archive(file, receipt.model_copy(update={"archive": digest(data)}))
    exact_file, exact = write_fixture(tmp_path)
    archive = daily.inspect_archive(exact_file, exact)
    forged = archive.model_copy(update={
        "rows": (archive.rows[0].model_copy(update={"close_paise": 10001}), *archive.rows[1:])
    })
    with pytest.raises(daily.ImportDenied, match="not_the_exact_synthetic_fixture"):
        daily.checked_export(daily.export_archive(forged))


def test_zip_requires_exact_member_and_rejects_path_traversal(private_nse_tmp_path):
    original, receipt = write_fixture(private_nse_tmp_path)
    _, _, rights, approval = private_simulation_record(private_nse_tmp_path)
    changed = BytesIO()
    with ZipFile(changed, "w") as zipped:
        zipped.writestr("../" + daily.report_name(receipt.session), b"untrusted bytes")
    data = changed.getvalue()
    original.write_bytes(data)
    private = daily.Receipt(
        classification="private-retrospective", session=receipt.session, received=receipt.received,
        archive=digest(data), archive_bytes=len(data), file_kind="zip",
        rights=approval["approved_rights_id"],
    )
    with pytest.raises(daily.ImportDenied, match="unexpected_udiff_archive_member"):
        daily.inspect_archive(original, private, rights, **approval)


def test_local_cli_excludes_prices_and_requires_explicit_distinct_export(tmp_path):
    file, receipt = write_fixture(tmp_path)
    path = tmp_path / "receipt.json"
    path.write_text(canonical(receipt.model_dump(mode="json")), encoding="utf-8")
    cwd = Path(__file__).resolve().parents[1]
    output = tmp_path / "checked.json"
    command = [sys.executable, "-B", "-m", "data.nse_fo_daily", str(file), "--receipt", str(path),
               "--private-export", str(output)]
    complete = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=20)
    report = json.loads(complete.stdout)
    assert complete.returncode == 0 and report["options"] == 3 and report["futures"] == 1
    assert "close_paise" not in complete.stdout and "10005" not in complete.stdout
    assert len(daily.checked_export(output.read_bytes()).rows) == 4
    rejected = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=20)
    assert rejected.returncode == 2 and json.loads(rejected.stdout)["status"] == "blocked"
