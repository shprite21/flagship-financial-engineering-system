"""Prepare the SEC publication ledger, run the registered terminal action and export it."""
import argparse
from collections import defaultdict
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'apps/engine'))
from evidence.storage import Store, canonical, digest
from qresearch.history import package, validate_history
from qresearch.published_profitability import ProfitabilityConfig
from qresearch.service import run


def annual_vintages(facts):
    pairs=defaultdict(lambda:defaultdict(set))
    for concept,rows in facts.items():
        for row in rows:
            if row['form'] not in ('10-K','10-K/A'):
                continue
            period=date.fromisoformat(row['end'])
            if period>date.fromisoformat(row['filed']):
                raise ValueError('SEC period ends after the recorded filing')
            if concept=='NetIncomeLoss':
                if not row.get('start') or not 330<=(period-date.fromisoformat(row['start'])).days+1<=400:
                    continue
            elif concept!='Assets' or row.get('start'):
                continue
            value=Decimal(str(row['val']))
            if not value.is_finite():
                raise ValueError('Nonfinite filing fact')
            pairs[row['accn'],row['filed'],row['end']][concept].add(value)
    def unique(values):
        return float(next(iter(values))) if len(values)==1 else None
    return [dict(accession=accn,filed=filed,end=end,income=unique(pair['NetIncomeLoss']),
                 assets=unique(pair['Assets'])) for (accn,filed,end),pair in sorted(pairs.items())]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--filings',type=Path,required=True,help='Mirrored filings.json or direct capture receipt directory')
    parser.add_argument('--prices',type=Path,required=True)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--store',type=Path,default=ROOT/'.data/flagship/evidence')
    parser.add_argument('--export',type=Path,required=True)
    args=parser.parse_args()
    protocol_bytes=(HERE/'protocol.json').read_bytes()
    protocol=json.loads(protocol_bytes)
    ids=protocol['issuers']
    if args.filings.is_dir():
        facts={}
        receipts=[]
        for symbol,cik in ids.items():
            facts[symbol]={}
            for concept in ('Assets','NetIncomeLoss'):
                receipt=json.loads((args.filings/f'{symbol}-{concept}.receipt.json').read_text())
                raw=(args.filings/receipt['sha256']).read_bytes()
                expected=f'https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{concept}.json'
                if receipt['url']!=expected or digest(raw)!=receipt['sha256']:
                    raise ValueError('Original SEC receipt does not match its data')
                data=json.loads(raw)
                if int(data['cik'])!=int(cik) or data['tag']!=concept or data['taxonomy']!='us-gaap':
                    raise ValueError('Incompatible SEC concept response')
                facts[symbol][concept]=data['units']['USD']
                receipts.append(receipt)
        distribution={'kind':'Direct SEC company-concept responses','receipts':receipts}
    else:
        content=args.filings.read_bytes()
        capture=json.loads(content)
        if capture['protocol_sha256']!=digest(protocol_bytes) or set(capture['facts'])!=set(ids):
            raise ValueError('Filing archive uses another protocol or population')
        facts=capture['facts']
        distribution={'kind':capture['source'],'revision':capture['revision'],'sha256':digest(content),
                      'mirror':capture['mirror'],'partitions_checked':len(capture['partitions']),
                      'unidentified_rows':sum(p.get('unidentified_rows',0) for p in capture['partitions']),
                      'sources':[p for p in capture['partitions'] if p['matched']]}
    price_hash=hashlib.sha256(args.prices.read_bytes()).hexdigest()
    manifest=json.loads(args.manifest.read_text())
    if price_hash!=protocol['price_sha256'] or price_hash!=manifest['processed_hashes']['adj_close.csv']:
        raise ValueError('Price snapshot does not match its manifest and the study protocol')
    prices=pd.read_csv(args.prices,usecols=['date',*ids],dtype={'date':str})
    prices=prices.loc[prices.date.str[:4].astype(int).isin(protocol['folds']),['date',*ids]]
    frame=validate_history(prices.to_dict('records'),list(ids))
    history=package('Six equities · SEC annual filings and adjusted closes',frame,list(ids),'USD',
        dict(kind='SEC annual profitability vintages',synthetic=False,protocol=protocol,
             protocol_sha256=digest(protocol_bytes),filing_distribution=distribution,
             vintages={asset:annual_vintages(facts[asset]) for asset in ids},price_sha256=price_hash,
             price_manifest_sha256=digest(args.manifest.read_bytes()),price_capture_utc=manifest['retrieved_utc']),
        ['Previously examined fixed cohort with retrospectively adjusted closes. Filing days use a one-day publication lag.'])
    db=Store(args.store)
    history_id=db.put('quant_dataset',history)
    key=run(db,'published-profitability',ProfitabilityConfig(history_id=history_id),lambda:False,lambda *_:None)
    result=db.get(key,'quant_result')
    args.export.parent.mkdir(parents=True,exist_ok=True)
    args.export.write_text(canonical(result),encoding='utf-8')
    report=result['results']['Profitability test']
    print(json.dumps(dict(history_id=history_id,result_id=key,protocol_sha256=digest(protocol_bytes),
        distribution={k:v for k,v in distribution.items() if k not in ('receipts','sources')},
        grade=result['data_integrity']['classification'],n_formations=len(report['formations']),
        eligible_counts=sorted({r['eligible'] for r in report['formations']}),
        metrics=report['metrics'],folds=report['annual_accounts'],decay=report['horizon_decay']),indent=2))


if __name__=='__main__':
    main()
