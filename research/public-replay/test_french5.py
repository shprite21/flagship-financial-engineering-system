from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from zipfile import ZipFile

import french5

HEAD = (
    "This file was created using the 202610 CRSP database.\r\n"
    "Notes\r\n\r\n  Average Value Weighted Returns -- Daily\r\n"
    ",Cnsmr,Manuf,HiTec,Hlth,Other\r\n"
)


def archive(text, member=french5.MEMBER):
    out = BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr(member, text)
    return out.getvalue()


class TestPublicReplay(TestCase):
    def test_metadata_without_raw_values_or_other_weighting(self):
        raw = archive(HEAD + "20261029,1,2,-99.99,4,5\r\n20261030,1,2,3,-999,5\r\n"
                             "\r\nEqual weighted\r\n20270101,1,2,3,4,5")
        digest = sha256(raw).hexdigest()
        metadata = french5.inspect_archive(raw, digest)
        self.assertEqual(metadata["rows"], 2)
        self.assertEqual(metadata["missing_cells"], 2)
        self.assertEqual(metadata["last_session"], "2026-10-30")
        self.assertNotIn("returns", metadata)
        self.assertEqual(metadata["source_archive_sha256"], digest)
        with self.assertRaisesRegex(ValueError, "digest changed"):
            french5.inspect_archive(raw)
        with TemporaryDirectory() as td:
            source = Path(td) / "source.zip"
            source.write_bytes(raw)
            argv = [sys.executable, str(Path(french5.__file__)), "inspect", str(source)]
            self.assertEqual(subprocess.run(argv, capture_output=True).returncode, 2)
            reply = subprocess.check_output(argv + ["--sha256", digest])
            self.assertEqual(json.loads(reply), metadata)

    def test_strict_member_date_and_values(self):
        cases = [
            (archive(HEAD, "../" + french5.MEMBER), "archive layout"),
            (archive(HEAD + "20261029,1,2,3,4"), "bad date or row width"),
            (archive(HEAD + "20261029,1,2,3,nan,5"), "bad return"),
            (archive(HEAD + "20261029,1,2,3,-105,5"), "invalid return"),
            (archive(HEAD + "20261029,1,2,3,4,5\n20261029,1,2,3,4,5"), "increase"),
            (archive(HEAD), "empty daily table"),
        ]
        for raw, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    french5.inspect_archive(raw, None)

    def test_content_addressed_write_refuses_overwrite_and_checkout(self):
        raw = archive(HEAD + "20261029,1,2,3,4,5")
        metadata = french5.inspect_archive(raw, None) | {
            "local_receipt_utc": datetime.now(timezone.utc).isoformat()}
        with self.assertRaisesRegex(ValueError, "outside the repository"):
            french5.save(raw, metadata, french5.CHECKOUT / "not-created")
        with TemporaryDirectory() as td:
            out = Path(td)
            saved, receipt = french5.save(raw, metadata, out)
            self.assertEqual(saved.read_bytes(), raw)
            self.assertEqual(saved.parent.name, metadata["source_archive_sha256"])
            self.assertEqual(json.loads(receipt.read_bytes()), metadata)
            with self.assertRaises(FileExistsError):
                french5.save(raw, metadata, out)


if __name__ == "__main__":
    main()
