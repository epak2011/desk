"""Bounded outcome maintenance reads. No sampling and no full-history download.

Select seven-day cohorts with the existing Python algorithm over a small index.
Fetch only their report fields, then hydrate at most 24 original rows for the
12 due scores and 12 incremental shadow backfills. Never persist a projection.
"""
from copy import deepcopy
import backend_layer as backend
import engine_evaluation as evaluation

MAX_RUN_BYTES = 32_000_000
MAX_FULL_ROWS = 24
BACKFILL_VERSION = 1
REPORT_FIELDS = (
    'id','ts','ticker','auto_logged','source','rule_action','rule_state','rule_engine_version',
    'rule_source','rule_implementation','rule_code_fingerprint','deployment_revision',
    'price','setup_score','reward_risk','rs','vol_ratio','trigger_kind','trigger_summary',
    'trigger_price','invalidation_price','stop_price','entry_is_projected',
    'decision_context','shadow_evaluations','outcome','shadow_backfill_version',
)
INDEX_FIELDS = ('id','ts','ticker','rule_action','auto_logged','source')


def project(entry):
    """Reference semantics for the database projection, used in parity tests."""
    row = {key:deepcopy(entry[key]) for key in REPORT_FIELDS if key in entry}
    receipt = entry.get('decision_receipt') or {}
    row['decision_receipt'] = {key:deepcopy(receipt.get(key)) for key in ('engine_version','confidence')}
    row['decision_inputs'] = {} if isinstance(entry.get('decision_inputs'),dict) else None
    row['_evaluation_projection'] = True
    return row


def eligible(row):
    return bool(row.get('auto_logged') or row.get('source') == 'rules_engine')


def population(rows):
    engine = [row for row in rows if eligible(row)]
    return {'total_count':len(rows), 'engine_count':len(engine),
            'cohorts':evaluation.independent_cohorts(engine,spacing_days=7)}


def report(rows, counts, *, as_of):
    value = evaluation.rules_performance_snapshot(rows,as_of=as_of)
    value['evidence_quality']['logged_count'] = counts['engine_count']
    value['evidence_quality']['ignored_non_rule_log_count'] = counts['total_count']-counts['engine_count']
    return value


def needs_backfill(row):
    return isinstance(row.get('decision_inputs'),dict) and row.get('shadow_backfill_version') != BACKFILL_VERSION


class OutcomeStore:
    def __init__(self):
        self.bytes_read = 0
        self.counts = {}
        self._storage_ids = {}

    def _read(self, query, params=()):
        """Size before transfer, reserve the shared ledger, and enforce a run cap.

        One repeatable-read transaction makes sizing and the subsequent read
        consistent. Failure never publishes a partial population.
        """
        backend.ensure_backend_schema()
        with backend.db_connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                    cur.execute("SET LOCAL statement_timeout = '60s'")
                    cur.execute('SELECT COUNT(*), COALESCE(SUM(octet_length(payload::text)+octet_length(id)),0) FROM ('+query+') AS sized',params)
                    count, size = cur.fetchone()
                    size = int(size)
                    if self.bytes_read + int(size*1.1)+1024 > MAX_RUN_BYTES:
                        raise backend.HistoryReadBudgetExceeded('Outcome maintenance run exceeds the 32 MB allowance; previous evidence preserved.')
                    reservation = backend.reserve_history_payload(cur,size)
                    cur.execute(query,params)
                    rows = cur.fetchall()
                    if len(rows) != count:
                        raise RuntimeError('Outcome evidence population changed during read')
        self.bytes_read += reservation['reserved_bytes']
        return rows

    def load(self):
        pairs = ','.join("'%s',entry->'%s'" % (key,key) for key in INDEX_FIELDS)
        rows = self._read('SELECT id, jsonb_build_object('+pairs+') AS payload FROM decisions_log')
        index=[]
        for storage_id,row in rows:
            row['_storage_id']=storage_id
            index.append(row)
        self.counts = population(index)
        chosen = self.counts.pop('cohorts')
        ids = [row['_storage_id'] for row in chosen]
        self._storage_ids = {str(row.get('id') or ''):row['_storage_id'] for row in chosen}
        if len(self._storage_ids) != len(ids) or any(not key for key in self._storage_ids):
            raise RuntimeError('Outcome cohort IDs are missing or duplicated; evidence withheld')
        if not ids: return []
        # JSON field names are fixed constants; source row IDs are bound parameters.
        fields = ','.join("'%s'" % key for key in REPORT_FIELDS)
        projection = """(SELECT COALESCE(jsonb_object_agg(key,value),'{}'::jsonb)
            FROM jsonb_each(entry) WHERE key IN ("""+fields+""")) || jsonb_build_object(
            'decision_inputs', CASE WHEN jsonb_typeof(entry->'decision_inputs')='object'
                 THEN '{}'::jsonb ELSE 'null'::jsonb END,
            'decision_receipt',jsonb_build_object('engine_version',entry->'decision_receipt'->'engine_version',
                 'confidence',entry->'decision_receipt'->'confidence'),
            '_evaluation_projection',true)"""
        rows = self._read('SELECT id, '+projection+' AS payload FROM decisions_log WHERE id=ANY(%s)',(ids,))
        if {row[0] for row in rows} != set(ids):
            raise RuntimeError('Outcome cohort detail is incomplete; evidence withheld')
        result={str(row.get('id') or ''):row for _,row in rows}
        if set(result) != set(self._storage_ids):
            raise RuntimeError('Outcome detail IDs disagree with the cohort index')
        return [result[str(row.get('id') or '')] for row in chosen]

    def full_rows(self, ids):
        ids=list(dict.fromkeys(str(value) for value in ids))
        if len(ids)>MAX_FULL_ROWS:
            raise ValueError('Outcome maintenance can hydrate at most 24 original rows per run')
        if not ids:return {}
        storage=[self._storage_ids[value] for value in ids]
        rows=self._read('SELECT id, entry AS payload FROM decisions_log WHERE id=ANY(%s)',(storage,))
        result={str(row.get('id') or ''):row for _,row in rows}
        if set(result)!=set(ids):
            raise RuntimeError('Original outcome records are incomplete; evidence withheld')
        return result

    def persist(self,entry):
        if entry.get('_evaluation_projection'):
            raise ValueError('Cannot save a compact evaluation projection as an original decision')
        fields={key:entry[key] for key in ('outcome','shadow_evaluations','shadow_backfill_version') if key in entry}
        with backend.db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute('UPDATE decisions_log SET entry=entry || %s::jsonb, updated_at=NOW() WHERE id=%s',
                    (backend.json_dumps(fields),self._storage_ids[str(entry['id'])]))
                if cur.rowcount != 1:
                    raise RuntimeError('Original decision disappeared; evaluation update withheld')
        backend._invalidate_decision_logs_cache()
