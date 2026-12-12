import copy
import pytest
from paper.models import Deployment,StrategySpec
from paper.service import PaperService
from paper.research_review import review_export


def test_draft_has_no_forward_performance_and_changed_state_is_rejected(tmp_path):
    def unavailable(_):raise ValueError('No feed')
    service=PaperService(tmp_path,unavailable)
    cfg=Deployment(name='Research control',market='US',currency='USD',universe=['SPY'],
        strategies=[StrategySpec(name='Control',adapter='allocation',reference='test',parameters={'weights':{'SPY':.9}})])
    result=service.create(cfg);export=service.ledger.export(result['id'])
    report=review_export(export)
    assert report['status']=='draft' and not report['broker_confirmed']
    assert all(x['observed_sessions']==0 and x['total_return'] is None for x in report['reviews'])
    altered=copy.deepcopy(export);altered['state']['status']='active'
    with pytest.raises(ValueError,match='checkpoint'):review_export(altered)
    altered=copy.deepcopy(export);altered['config']['spec']['capital']*=2
    with pytest.raises(ValueError,match='strategy'):review_export(altered)
