"""Capture the twelve public SEC concept responses used by the registered study."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import time
import urllib.request

HERE = Path(__file__).resolve().parent
CONCEPTS = ('NetIncomeLoss', 'Assets')
AGENT = 'Flagship Financial Engineering System research (+https://github.com/shprite21/flagship-financial-engineering-system)'


def check_response(raw, cik, concept):
    body = json.loads(raw)
    if (int(body['cik']) != int(cik) or body['taxonomy'] != 'us-gaap' or body['tag'] != concept
            or not body['units'].get('USD')):
        raise ValueError(f'Unexpected SEC response for {cik} {concept}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    folder = args.directory
    folder.mkdir(parents=True, exist_ok=True)
    protocol_bytes = (HERE/'protocol.json').read_bytes()
    protocol = json.loads(protocol_bytes)
    receipts = []
    for asset, cik in protocol['issuers'].items():
        for concept in CONCEPTS:
            url = f'https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{concept}.json'
            receipt_path = folder/f'{asset}-{concept}.receipt.json'
            if receipt_path.exists():
                receipt = json.loads(receipt_path.read_text())
                raw = (folder/receipt['sha256']).read_bytes()
                if receipt['url'] != url or hashlib.sha256(raw).hexdigest() != receipt['sha256']:
                    raise ValueError(f'Saved receipt mismatch for {asset} {concept}')
                check_response(raw,cik,concept)
            else:
                with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent':AGENT}), timeout=30) as response:
                    raw = response.read()
                    retrieved = datetime.now(timezone.utc).isoformat()
                check_response(raw,cik,concept)
                sha256 = hashlib.sha256(raw).hexdigest()
                target = folder/sha256
                if target.exists():
                    if target.read_bytes() != raw:
                        raise ValueError('Saved SEC response differs from its fingerprint')
                else:
                    with target.open('xb') as output:
                        output.write(raw)
                receipt = dict(asset=asset,cik=cik,concept=concept,url=url,sha256=sha256,
                               received_utc=retrieved)
                with receipt_path.open('x',encoding='utf-8') as output:
                    json.dump(receipt,output)
                time.sleep(1)
            receipts.append(receipt)
    print(json.dumps(dict(protocol_sha256=hashlib.sha256(protocol_bytes).hexdigest(),
                          sources=receipts),indent=2))


if __name__=='__main__':
    main()
