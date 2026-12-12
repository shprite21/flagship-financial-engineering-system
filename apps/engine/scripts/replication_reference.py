"""Run from apps/engine with python -m scripts.replication_reference."""
import json
from pathlib import Path

from qresearch.replication import EuropeanTerms, replication
from qresearch.service import PROVENANCE

TARGET = Path(__file__).resolve().parents[2] / 'web/lib/flagship/replication-reference.json'


def reference():
    terms = EuropeanTerms(spot=100, strike=100, maturity_years=1, rate=.05, volatility=.2)
    output = replication(terms)
    return dict(configuration=terms.model_dump(), results=output['results'], limitations=output['limitations'],
                source_hashes={name: PROVENANCE['source_hashes'][name] for name in ('options.py', 'replication.py')})


if __name__ == '__main__':
    TARGET.write_text(json.dumps(reference(), separators=(',', ':'), allow_nan=False)+'\n', encoding='utf-8')
