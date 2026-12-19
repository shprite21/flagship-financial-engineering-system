"""Verify the CAS field definition separately from dated instrument eligibility."""
from io import BytesIO
import json
from xml.etree import ElementTree
from zipfile import ZipFile

from capture import exchange, stored_bytes
from identity import HERE, STORE, verify_receipts

ARCHIVE = STORE / "cas-master-20260803-v1"
SOURCES = {"format": exchange("content/circulars/CMTR73845.zip")}
EVIDENCE = HERE / "auction-field.json"


def read_definition(raw):
    with ZipFile(BytesIO(raw)) as notice:
        xlsx = notice.read("Annexure A.xlsx")
    with ZipFile(BytesIO(xlsx)) as workbook:
        strings = ["".join(item.itertext()) for item in
                   ElementTree.fromstring(workbook.read("xl/sharedStrings.xml"))]
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        cells = {}
        for cell in sheet.findall(".//{*}c"):
            value = cell.findtext("{*}v")
            if value is None:
                continue
            name = cell.attrib["r"]
            if name in cells:
                raise ValueError("Duplicate worksheet coordinate")
            cells[name] = strings[int(value)] if cell.get("t") == "s" else value
    if (cells["B4"] != "NSE_CM_security_ddmmyyyy.csv.gz" or cells["C5"] != "24"
            or cells["H5"] != "ElgbltyRETDBTMkt" or cells["I5"] != "ElgbltyClsgAuctnSsn"
            or cells["F5"] != "Eligibility for Closing Auction Session"
            or " ".join(cells["G5"].split()) != (
                "0 - Not Eligible in Closing Auction Session 1 - Eligible in Closing Auction Session")):
        raise ValueError("Review the revised NSE field definition")
    return dict(filename=cells["B4"], column=int(cells["C5"]), previous=cells["H5"], name=cells["I5"],
                values={"0": False, "1": True})


def verify(directory=ARCHIVE):
    pinned = json.loads(EVIDENCE.read_bytes())
    receipts = json.loads((directory / "receipts.json").read_bytes())
    supplied = {"format": receipts["format"]}
    verify_receipts(supplied, pinned["sources"], SOURCES)
    raw = stored_bytes(directory, "format", supplied["format"], SOURCES)
    definition = read_definition(raw)
    if definition != pinned["definition"]:
        raise ValueError("Recorded auction field differs")
    return definition


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True))
    print("Field definition only. The August 3, 2026 security flags are not established.")
