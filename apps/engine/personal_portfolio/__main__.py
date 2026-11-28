"""Stage local files without confirming them, or verify a frozen private report."""
import argparse
import json
import re
from pathlib import Path
from .imports import MAX_BYTES, inspect
from .service import reproduce
from .store import Ledger

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('audit')
    p=sub.add_parser('reconstruct')
    p.add_argument('--funding',required=True,choices=['bank','broker'])
    p.add_argument('--bank-transfers',action='store_true',required=True)
    p=sub.add_parser('backfill')
    p.add_argument('start')
    p.add_argument('end')
    p=sub.add_parser('stage')
    p.add_argument('files',nargs='+',type=Path)
    p.add_argument('--date',default='')
    p.add_argument('--funding',choices=['bank','broker'],default=None)
    p=sub.add_parser('reproduce')
    p.add_argument('manifest',type=Path)
    args=parser.parse_args()
    if args.action=='reproduce':
        reproduce(json.loads(args.manifest.read_text(encoding='utf-8')))
        print('Frozen private result reproduced.')
        return
    ledger=Ledger()
    if args.action=='audit':
        from .service import save_report
        from .reconstruction import write_audit
        saved=save_report(ledger,{})
        with ledger.db() as db:report=json.loads(db.execute('SELECT body FROM reports WHERE id=?',(saved['id'],)).fetchone()[0])
        print(write_audit(ledger,report))
        print('Frozen report',saved['id'])
        return
    if args.action=='backfill':
        from .market_history import backfill,adjusted_history,plan_key
        from .account import history
        from .service import read_inputs
        records=read_inputs(ledger)['records']
        assets={r['instrument'] for r in records if r.get('instrument','').startswith('IN') and r['kind'] in ('buy','sell','holding','executed_order')}
        funds={plan_key(r['name']):r['instrument'] for r in records if r.get('wrapper')=='fund' and r.get('name') and r.get('instrument','').startswith('scheme:') and 'direct' in r['instrument'].split() and 'growth' in r['instrument'].split()}
        positions=history(records,args.end)
        bse={d:{h['instrument'] for h in s['holdings'] if h['instrument'] in assets and h['units']>0} for d,s in positions.items()}
        print(backfill(ledger.root,args.start,args.end,assets,funds,bse))
        print('Adjusted-history exceptions:',adjusted_history(ledger,args.start,args.end))
        return
    if args.action=='reconstruct':
        from .reconstruction import rebuild
        print(json.dumps(rebuild(ledger,args.funding,args.bank_transfers)))
        return
    for f in args.files:
        if not 0<f.stat().st_size<=MAX_BYTES: raise ValueError('Each file must be non-empty and no larger than 3.5 MB')
        raw=f.read_bytes()
        meta,_=inspect(raw)
        opts={'account':'Groww'}
        # The exported holding statement name includes its dated snapshot.
        stamp=re.search(r'_(\d\d)-(\d\d)-(\d{4})\.xlsx$',f.name,re.I)
        if args.date: opts['date']=args.date
        elif stamp: opts['date']='-'.join(reversed(stamp.groups()))
        if args.funding: opts['funding']=args.funding
        result=ledger.preview(ledger.file(raw),options=opts)
        print(meta['profile'],result['total'],'source rows staged for review')
if __name__=='__main__': main()
