"""A read-only projection of immutable jobs, their final events and saved quantitative results."""
import sqlite3
from pydantic import BaseModel, ConfigDict, Field


class ExperimentPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    hypothesis: str = Field(default="", max_length=1000)
    baseline: str = Field(default="", max_length=240)
    family: str = Field(default="", max_length=160)
    fold: str = Field(default="", max_length=160)
    data_rights: str = Field(default="", max_length=240)
    parent_result_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def search(store, query, status, finding, offset, limit):
    # Select small JSON fields in SQLite. Raw prices, code and full trial ledgers stay in the store.
    sql = """
    WITH attempts AS (
        SELECT j.id, j.created, j.body AS job, e.action AS status, e.body AS event,
               r.id AS result_id, r.kind AS result_kind, r.body AS result
        FROM artifacts j
        LEFT JOIN events e ON e.seq=(SELECT MAX(seq) FROM events WHERE artifact=j.id)
        LEFT JOIN artifacts r ON r.id=json_extract(e.body,'$.artifact_id') AND e.action='completed'
        WHERE j.kind='job'
        UNION ALL
        SELECT r.id, r.created, NULL, 'completed', NULL, r.id, r.kind, r.body
        FROM artifacts r WHERE r.kind='quant_result' AND NOT EXISTS (
            SELECT 1 FROM events e WHERE e.action='completed' AND json_extract(e.body,'$.artifact_id')=r.id)
    ), summaries AS (
        SELECT id, created, result_id, result_kind, COALESCE(status,'registered') AS status,
           COALESCE(json_extract(job,'$.label'),json_extract(result,'$.action')) AS action,
           json_extract(result,'$.name') AS name,
           COALESCE(NULLIF(json_extract(job,'$.request.plan.hypothesis'),''),
                    json_extract(result,'$.inputs.history.source.protocol.hypothesis')) AS hypothesis,
           COALESCE(NULLIF(json_extract(job,'$.request.plan.family'),''),
                    json_extract(result,'$.inputs.history.source.protocol.protocol')) AS family,
           COALESCE(NULLIF(json_extract(job,'$.request.plan.baseline'),''),
                    CASE WHEN json_extract(result,'$.action')='dated-allocation' THEN 'Static allocation' END) AS baseline,
           COALESCE(NULLIF(json_extract(job,'$.request.plan.fold'),''),
                    json_extract(result,'$.inputs.history.source.protocol.windows')) AS fold,
           NULLIF(json_extract(job,'$.request.plan.data_rights'),'') AS data_rights,
           COALESCE(json_extract(result,'$.data_integrity.classification'),
                    json_extract(result,'$.results."Formation coverage".metrics.classification'),
                    CASE WHEN json_extract(result,'$.synthetic')=1 THEN 'Synthetic' END) AS integrity,
           COALESCE(json_extract(job,'$.request.plan.parent_result_id'),
                    NULLIF(json_extract(result,'$.configuration.source_result_id'),'')) AS parent,
           json_extract(job,'$.request.configuration_sha256') AS configuration_sha256,
           json_extract(event,'$.reason') AS reason, json_extract(event,'$.failure_type') AS failure_type,
           CASE WHEN json_extract(result,'$.action')='dated-allocation' THEN (
              SELECT CASE WHEN json_extract(value,'$.lower_95')<=0 AND json_extract(value,'$.upper_95')>=0
                          THEN 'inconclusive' WHEN json_extract(value,'$.lower_95')>0 THEN 'positive'
                          WHEN json_extract(value,'$.upper_95')<0 THEN 'negative' END
              FROM json_each(json_extract(result,'$.results."Paired uncertainty".intervals'))
              WHERE json_extract(value,'$.cost_multiplier')=1 AND json_extract(value,'$.block_sessions')=4
                AND json_extract(value,'$.policy')='combined' LIMIT 1)
           END AS finding
        FROM attempts
    )
    SELECT * FROM summaries
    WHERE (:status='' OR status=:status) AND (:finding='' OR finding=:finding)
      AND (:query='' OR instr(lower(id || ' ' || COALESCE(result_id,'') || ' ' || COALESCE(action,'') || ' ' ||
          COALESCE(name,'') || ' ' || COALESCE(family,'') || ' ' || COALESCE(hypothesis,'') || ' ' ||
          COALESCE(baseline,'') || ' ' || COALESCE(reason,'') || ' ' || COALESCE(parent,'')),lower(:query))>0)
    ORDER BY created DESC, id DESC LIMIT :limit OFFSET :offset
    """
    with store.db() as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(sql, dict(query=query.strip(), status=status, finding=finding,
                                    offset=offset, limit=limit+1)).fetchall()
    return dict(items=[dict(row) for row in rows[:limit]], has_more=len(rows)>limit)
