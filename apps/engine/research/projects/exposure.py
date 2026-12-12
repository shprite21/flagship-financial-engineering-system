"""Local exposure to reserved data, based on journal order and immutable project captures."""
import json

from evidence.storage import canonical, now
from fastapi import HTTPException


def exposure_records(connection):
    """Read source metadata only. Events in sequence order distinguish exposure from later reuse."""
    sql = """
        SELECT e.seq, e.created, e.artifact, e.action, d.id,
               json_extract(d.body, '$.snapshot.dataset_hash'),
               json_extract(d.body, '$.partition'), json_extract(d.body, '$.request'),
               json_extract(d.body, '$.lineage.start'), json_extract(r.body, '$.spec.market'),
               json_extract(e.body, '$.exposure')
        FROM events e
        LEFT JOIN artifacts t ON e.action='results_inspected' AND t.kind='project_trial'
             AND t.id=json_extract(e.body,'$.trial_id')
        JOIN artifacts d ON d.kind='project_dataset' AND d.id=CASE e.action
            WHEN 'results_inspected' THEN json_extract(t.body,'$.dataset_id')
            ELSE json_extract(e.body,'$.dataset_id') END
        JOIN artifacts r ON r.id=json_extract(d.body,'$.revision_id') AND r.kind='project_revision'
        WHERE e.action IN ('oos_revealed','results_inspected')
          AND e.artifact=json_extract(d.body,'$.project_id')
        ORDER BY e.seq
    """
    records = []
    seen = set()
    for seq, created, owner, action, dataset, fingerprint, partition, request, start, market, frozen in connection.execute(sql):
        if (dataset, action) in seen:
            continue
        seen.add((dataset, action))
        records.append(dict(seq=seq, at=created, project_id=owner, action=action, dataset_id=dataset,
                            fingerprint=fingerprint, partition=json.loads(partition), request=json.loads(request),
                            start=start, market=market, frozen=json.loads(frozen) if frozen else None))
    return records


def assess_exposure(dataset, market, records):
    """Count exact overlapping rows once. Different bytes can establish only a calendar overlap."""
    partition = dataset['partition']
    fingerprint = dataset['dataset_hash']
    cutoff = partition['development_observations']
    end = cutoff + partition['holdout_observations']
    request = dataset['request']
    sources = []
    covered = set()
    for event in records:
        if event['dataset_id'] == dataset['id'] and event['action'] == 'oos_revealed':
            # Later revisions or algorithm changes cannot relabel the original disclosure.
            # A different capture of identical bytes must still show this access.
            if event['frozen'] is not None:
                return event['frozen']
            break  # Older records can only be reconstructed up to their own reveal.
        if market != event['market']:
            continue
        earlier = event['partition']
        reserved = event['action'] == 'oos_revealed'
        is_exact = event['fingerprint'] == fingerprint
        if is_exact:
            first = earlier['development_observations'] if reserved else 0
            last = earlier['development_observations'] + (earlier['holdout_observations'] if reserved else 0)
            intersection = range(max(cutoff, first), min(end, last))
            if not intersection:
                continue
            covered.update(intersection)
        else:
            comparable = (request['data_mode'] == event['request']['data_mode']
                          and request['benchmark'] == event['request']['benchmark']
                          and set(request['symbols']) == set(event['request']['symbols']))
            if not comparable:
                continue
        period_start = earlier['holdout_start'] if reserved else event['start']
        period_end = earlier['holdout_end'] if reserved else earlier['development_end']
        start = max(partition['holdout_start'][:10], period_start[:10])
        stop = min(partition['holdout_end'][:10], period_end[:10])
        if start > stop:
            continue
        sources.append(dict(project_id=event['project_id'], dataset_id=event['dataset_id'],
            access=event['action'], recorded_at=event['at'], overlap_start=start, overlap_end=stop,
            match='identical_panel' if is_exact else 'calendar_only',
            exact_sessions=len(intersection) if is_exact else None))
    disclosed = bool(dataset.get('prior_run_id')) or partition['label'].startswith('Pseudo-OOS')
    if covered:
        label = 'Previously accessed locally'
    elif disclosed:
        label = 'Prior inspection disclosed'
    elif sources:
        label = 'Potential overlap on different data versions'
    else:
        label = 'No matching prior project access recorded'
    return dict(label=label, exact_sessions=len(covered), reserved_sessions=partition['holdout_observations'],
                previously_inspected=disclosed, genuinely_unseen='NO' if covered or disclosed else 'UNKNOWN',
                sources=sources)


def consume(store, dataset, market, trial_id, reason):
    """Reserve and timestamp access atomically, including across independent service processes."""
    project = dataset['project_id']
    with store.db() as connection:
        connection.execute('BEGIN IMMEDIATE')
        prior = connection.execute("""SELECT 1 FROM events WHERE artifact=? AND action='oos_revealed'
            AND json_extract(body,'$.dataset_hash')=? LIMIT 1""", (project, dataset['dataset_hash'])).fetchone()
        if prior:
            raise HTTPException(409, 'This dataset holdout has been consumed; inspect the retained result')
        audit = assess_exposure(dataset, market, exposure_records(connection))
        label = dataset['partition']['label']
        if audit['exact_sessions']:
            label = f"Pseudo-OOS: prior local access to {audit['exact_sessions']} of {audit['reserved_sessions']} reserved sessions"
        elif audit['sources'] and not audit['previously_inspected']:
            label = 'Reserved retrospective holdout with overlapping dates in a different data version'
        event = dict(trial_id=trial_id, dataset_id=dataset['id'], dataset_hash=dataset['dataset_hash'],
                     reason=reason, label=label, exposure=audit)
        connection.execute('INSERT INTO events(artifact,action,body,created) VALUES(?,?,?,?)',
                           (project, 'oos_revealed', canonical(event), now()))
        return event
