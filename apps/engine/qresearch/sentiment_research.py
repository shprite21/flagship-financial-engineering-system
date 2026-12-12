"""First-seen financial text feature contract; missing is never neutral."""
import hashlib
import re
import numpy as np
import pandas as pd


def available_posts(posts):
    required={'id','text','created_at','first_seen_at','scored_at','positive','negative','neutral','asset_relevant'}
    if not required.issubset(posts.columns):
        raise ValueError('Missing first-seen sentiment fields: '+', '.join(sorted(required-set(posts.columns))))
    x=posts.copy()
    for name in ['created_at','first_seen_at','scored_at']:
        x[name]=pd.to_datetime(x[name],utc=True,errors='coerce',format='mixed')
    valid=x[['created_at','first_seen_at','scored_at']].notna().all(axis=1)
    scores=x[['positive','negative','neutral']].to_numpy(float)
    valid &= np.isfinite(scores).all(axis=1)&(scores>=0).all(axis=1)&(scores<=1).all(axis=1)&np.isclose(scores.sum(axis=1),1)
    valid &= x.asset_relevant.eq(True)
    if 'spam' in x:valid &= ~x.spam.eq(True)
    if 'bot' in x:valid &= ~x.bot.eq(True)
    x=x.loc[valid].copy()
    x['available_at']=x[['created_at','first_seen_at','scored_at']].max(axis=1)
    x['text_hash']=x.text.fillna('').map(lambda t:hashlib.sha256(re.sub(r'\s+',' ',str(t).strip().lower()).encode()).hexdigest())
    x=x.sort_values(['available_at','id'],kind='stable').drop_duplicates('id').drop_duplicates('text_hash')
    x['sentiment']=x.positive-x.negative
    x['confidence']=x[['positive','negative','neutral']].max(axis=1)
    return x,dict(input_rows=len(posts),retained_rows=len(x),excluded_rows=len(posts)-len(x),
        engagement_used=False,bot_labels_available='bot' in posts,spam_labels_available='spam' in posts,
        scope='Supplied relevance/spam/bot labels are metadata, not independently verified classifications')


def sentiment_features(posts,origins,half_life_hours=6,max_age_hours=72):
    if half_life_hours<=0 or max_age_hours<=0:raise ValueError('Positive decay/window required')
    x,audit=available_posts(posts)
    times=pd.DatetimeIndex(pd.to_datetime(origins,utc=True))
    if times.has_duplicates or not times.is_monotonic_increasing:raise ValueError('Unique chronological origins required')
    rows=[]
    for now in times:
        # Strict availability before close: boundary posts enter the next decision.
        age=(now-x.available_at).dt.total_seconds()/3600
        eligible=(age>0)&(age<=max_age_hours)
        recent=x.loc[eligible]; weights=recent.confidence.to_numpy()*2**(-age[eligible].to_numpy()/half_life_hours)
        if len(recent) and weights.sum()>0:
            mean=float(np.average(recent.sentiment,weights=weights))
            dispersion=float(np.average((recent.sentiment-mean)**2,weights=weights))
        else:mean=dispersion=np.nan
        rows.append(dict(time=now,decayed_sentiment=mean,dispersion=dispersion,
            observed_posts=int(((age>0)&(age<=1)).sum()),has_available_sentiment=bool(len(recent)),
            sampled_activity=float(weights.sum())))
    result=pd.DataFrame(rows).set_index('time')
    result['sentiment_acceleration']=result.decayed_sentiment.diff().diff()
    result['sentiment_surprise']=result.decayed_sentiment-result.decayed_sentiment.shift(1).rolling(24,min_periods=6).mean()
    result['abnormal_sampled_activity']=result.sampled_activity-result.sampled_activity.shift(1).rolling(24,min_periods=6).mean()
    return result,audit


def aggregate_extensions(frame):
    """Retrospective aggregate-only features; cannot reconstruct first-seen provenance."""
    result=frame.copy()
    observed=result['sentiment'].where(result['has_posts'].astype(bool))
    result['sentiment_surprise']=observed-observed.shift(1).rolling(72,min_periods=6).mean()
    result['sentiment_acceleration']=observed.diff().diff()
    result['activity_surprise']=result['post_count']-result['post_count'].shift(1).rolling(72,min_periods=12).mean()
    result['sentiment_trend_interaction']=observed*result['return_24h']
    return result
