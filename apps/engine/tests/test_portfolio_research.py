import numpy as np
import pytest
from qresearch.portfolio_research import allocate, POLICIES


@pytest.mark.parametrize('policy',POLICIES)
def test_common_constraints_and_variance_contribution_identity(policy):
    r=np.random.default_rng(52).normal(.0002,.01,(100,4))
    w,diagnostics=allocate(r,policy,cap=.35)
    assert w.sum()==pytest.approx(1)
    assert w.min()>=-1e-8 and w.max()<=.35+1e-8
    cov=np.array(diagnostics['covariance'])
    assert sum(diagnostics['component_variance'])==pytest.approx(w@cov@w)


def test_minimum_variance_matches_independent_dense_simplex_grid():
    rng=np.random.default_rng(33)
    r=rng.normal(0,[.01,.03],(300,2))
    w,d=allocate(r,'minimum_variance',cap=1,cost_bps=0,window_covariance='sample')
    cov=np.array(d['covariance'])
    grid=np.column_stack([np.linspace(0,1,10001),np.linspace(1,0,10001)])
    objective=np.einsum('ij,jk,ik->i',grid,cov,grid)
    assert w@cov@w<=objective.min()+1e-10
