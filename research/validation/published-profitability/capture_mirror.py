"""Extract the stipulated SEC concepts from a pinned public Company Facts mirror.

Requires requests and pyarrow. Read each Parquet issuer column before downloading
complete partitions containing a selected issuer. Cache receipts for resumption.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import struct
from uuid import uuid4

import pyarrow.parquet as pq
import requests

from capture import CONCEPTS, HERE

REPO = 'syncster-data/economic-data'
REV = '10990903244941e14a354db9882057f32968a2a7'
DIRECTORY = 'sec/companyfacts/facts'
PREFIX = f'https://huggingface.co/datasets/{REPO}/resolve/{REV}/'


def atomic(path,data):
    pending = path.with_suffix('.'+uuid4().hex+'.tmp')
    pending.write_bytes(data)
    pending.replace(path)


def read_range(url, first, last, size):
    response = requests.get(url,headers={'Range':f'bytes={first}-{last}'},timeout=30)
    response.raise_for_status()
    if response.status_code != 206 or response.headers.get('Content-Range') != f'bytes {first}-{last}/{size}':
        raise ValueError(f'Archive byte range mismatch for {url}')
    if len(response.content) != last-first+1:
        raise ValueError('Truncated archive byte range')
    return response.content


def parquet_issuers(url,size):
    tail = read_range(url,max(0,size-8192),size-1,size)
    footer = struct.unpack('<I',tail[-8:-4])[0]
    if tail[-4:] != b'PAR1' or footer+8>len(tail):
        raise ValueError('Unexpected archive footer')
    sparse = bytearray(size)
    sparse[:4] = b'PAR1'
    sparse[-len(tail):] = tail
    meta = pq.read_metadata(io.BytesIO(sparse))
    for i in range(meta.num_row_groups):
        group = meta.row_group(i)
        column = next(group.column(j) for j in range(group.num_columns) if group.column(j).path_in_schema=='cik')
        start = column.dictionary_page_offset if column.has_dictionary_page else column.data_page_offset
        end = start+column.total_compressed_size
        sparse[start:end] = read_range(url,start,end-1,size)
    data = pq.read_table(io.BytesIO(sparse),columns=['cik'])
    if data.num_rows!=meta.num_rows:
        raise ValueError(f'Incomplete issuer index in {url}')
    codes=data.column('cik')
    return {int(cik) for cik in codes.unique().to_pylist() if cik is not None}, codes.null_count


def capture(directory):
    protocol = json.loads((HERE/'protocol.json').read_text())
    wanted = {int(cik):symbol for symbol,cik in protocol['issuers'].items()}
    directory.mkdir(parents=True,exist_ok=True)
    url = f'https://huggingface.co/api/datasets/{REPO}/tree/{REV}/{DIRECTORY}?limit=100'
    files = []
    while url:
        response=requests.get(url,timeout=30)
        response.raise_for_status()
        files.extend(response.json())
        url=response.links.get('next',{}).get('url')
    if len(files)!=420 or len({f['path'] for f in files})!=420:
        raise ValueError('Unexpected partition index for this exact revision')

    def inspect(part):
        name=Path(part['path']).name
        receipt=directory/(name+'.json')
        part_hash=part['lfs']['oid']
        url=PREFIX+part['path']
        if receipt.exists():
            index=json.loads(receipt.read_text())
            if index['sha256'] != part_hash:
                raise ValueError('Cached partition identity mismatch')
        else:
            issuers,unidentified=parquet_issuers(url,part['size'])
            index=dict(sha256=part_hash,matched=sorted(issuers & wanted.keys()),url=url,
                       unidentified_rows=unidentified,
                       checked_utc=datetime.now(timezone.utc).isoformat())
            atomic(receipt,json.dumps(index).encode())
        if not index['matched']:
            return index,[]
        cache=directory/name
        if not cache.exists():
            response=requests.get(url,timeout=45)
            response.raise_for_status()
            if hashlib.sha256(response.content).hexdigest()!=part_hash:
                raise ValueError('Downloaded partition checksum differs from pinned LFS object')
            atomic(cache,response.content)
        raw=cache.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=part_hash:
            raise ValueError('Cached partition checksum mismatch')
        table=pq.read_table(io.BytesIO(raw),filters=[('taxonomy','=','us-gaap'),('unit','=','USD'),
                                                     ('tag','in',CONCEPTS),('form','in',['10-K','10-K/A'])])
        return index,[r for r in table.to_pylist() if r['cik'] is not None and int(r['cik']) in wanted]

    facts={s:{k:[] for k in CONCEPTS} for s in wanted.values()}
    indices=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for index,rows in pool.map(inspect,files):
            indices.append(index)
            for row in rows:
                facts[wanted[int(row['cik'])]][row['tag']].append({k:row[k] for k in ('accn','form','start','end','val','filed')})
    archive=dict(mirror=REPO,revision=REV,source='SEC Company Facts distributed as Parquet by the named mirror',
                 protocol_sha256=hashlib.sha256((HERE/'protocol.json').read_bytes()).hexdigest(),
                 partitions=indices,facts=facts)
    serialized=json.dumps(archive,sort_keys=True,separators=(',',':')).encode()
    atomic(directory/'filings.json',serialized)
    print(json.dumps(dict(sha256=hashlib.sha256(serialized).hexdigest(),partitions=len(indices),
        matched_partitions=sum(bool(i['matched']) for i in indices),
        counts={s:{k:len(v) for k,v in metrics.items()} for s,metrics in facts.items()}),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    capture(parser.parse_args().directory)
