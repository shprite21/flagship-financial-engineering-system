import numpy as np
import pandas as pd
from qresearch.sentiment_research import sentiment_features


def fixture():
    return pd.DataFrame([dict(id='a',text='Bitcoin rises',created_at='2026-01-01T00:00Z',
        first_seen_at='2026-01-01T02:00Z',scored_at='2026-01-01T03:00Z',positive=.8,negative=.1,neutral=.1,asset_relevant=True)])


def test_first_seen_scoring_and_exact_boundary_never_backfill():
    origins=pd.date_range('2026-01-01',periods=6,freq='h',tz='UTC')
    out,_=sentiment_features(fixture(),origins)
    assert out.decayed_sentiment.iloc[:4].isna().all()
    assert np.allclose(out.decayed_sentiment.iloc[4:],.7)
    assert not out.has_available_sentiment.iloc[:4].any()


def test_duplicate_and_future_records_do_not_change_prior_features():
    x=fixture();origins=pd.date_range('2026-01-01',periods=6,freq='h',tz='UTC')
    a,_=sentiment_features(x,origins)
    y=x.copy();y['id']='b'
    b,audit=sentiment_features(pd.concat([x,y]),origins)
    pd.testing.assert_frame_equal(a,b)
    assert audit['excluded_rows']==1
    y['first_seen_at']='2026-02-01T00:00Z';y['text']='Different Bitcoin text'
    c,_=sentiment_features(pd.concat([x,y]),origins)
    pd.testing.assert_frame_equal(a,c)
