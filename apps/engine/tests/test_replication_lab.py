import json
import math

import pytest
from evidence.storage import Store
from qresearch.replay import replay
from qresearch.replication import EuropeanTerms, replication
from qresearch.service import run
from scripts.replication_reference import TARGET, reference


@pytest.mark.parametrize('changes', [{}, {'maturity_years': 0}, {'volatility': 0, 'rate': -.1},
                                     {'spot': .01, 'strike': 1e6, 'volatility': 3, 'maturity_years': 10},
                                     {'maturity_years': 1e-300, 'volatility': 1e-300}])
def test_replication_matches_contract_and_bounds(changes):
    terms = EuropeanTerms(**changes)
    data = replication(terms)['results']['Replication']
    assert data['metrics']['parity_pass']
    for row in data['payoffs']:
        assert row['call_bond'] == pytest.approx(max(row['spot'], terms.strike))
        assert row['call_bond'] == pytest.approx(row['put_share'])
    bond = terms.strike*math.exp(-terms.rate*terms.maturity_years)
    for row in data['curve']:
        assert max(0, row['spot']-bond)-1e-8 <= row['call'] <= row['spot']+1e-8
        assert max(0, bond-row['spot'])-1e-8 <= row['put'] <= bond+1e-8
        assert row['call']-row['put'] == pytest.approx(row['spot']-bond, abs=1e-8)


def test_reference_and_independent_price_deltas():
    ref = reference()
    assert json.loads(TARGET.read_text(encoding='utf-8')) == ref
    metrics = ref['results']['Replication']['metrics']
    assert metrics['call'] == pytest.approx(10.450583572185565)
    assert metrics['fd_call_delta'] == pytest.approx(.6368306511756191, abs=1e-8)
    assert abs(metrics['delta_residual']) < 1e-15
    kink = replication(EuropeanTerms(maturity_years=0))['results']['Replication']['metrics']
    assert kink['fd_call_delta'] is None and kink['delta_residual'] is None
    with pytest.raises(InterruptedError):
        replication(EuropeanTerms(), cancel=lambda:True)


def test_frozen_result_replays(tmp_path):
    db = Store(tmp_path)
    key = run(db, 'replication-lab', EuropeanTerms(), lambda:False, lambda *_:None)
    path = tmp_path/'export.json'
    path.write_text(json.dumps(db.get(key, 'quant_result')), encoding='utf-8')
    assert replay(path)['exact']
