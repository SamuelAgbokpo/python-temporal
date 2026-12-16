# activities/mongo_to_bq_staging_activity.py
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from temporalio import activity
from common.eligibility import extra_query_for_collection  # ✅ single source of truth

logger = logging.getLogger("etl_mongo_to_bq")
logger.setLevel(logging.INFO)

# -----------------------------
# Env / Config
# -----------------------------
BQ_PROJECT = os.getenv("BQ_PROJECT")  # optional
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")
BQ_STAGING_DATASET = os.getenv("BQ_STAGING_DATASET", "accelerate_db")
BQ_STAGING_PREFIX = os.getenv("BQ_STAGING_PREFIX", "stg_")

DEFAULT_DATE_FIELD = os.getenv("DATE_FIELD", "updatedAt")

DEFAULT_FORCE_STRING_FIELDS = {
    "client_request_payload",
    "client_request_url",
    "client_response_payload",
    "provider_request_payload",
    "provider_response_payload",
    "request_payload",
    "response_payload",
    "payload",
    "metadata",
    "extra",
    "headers",
    "raw",
    "body",
    "request",
    "response",
}

ENV_FORCE_STRING_FIELDS = {
    f.strip()
    for f in (os.getenv("BQ_JSON_FORCE_STRING_FIELDS", "") or "").split(",")
    if f.strip()
}

FORCE_STRING_FIELDS = DEFAULT_FORCE_STRING_FIELDS | ENV_FORCE_STRING_FIELDS

MONGO_FETCH_BATCH = int(os.getenv("MONGO_FETCH_BATCH", "2000"))
BQ_LOAD_TIMEOUT_SEC = int(os.getenv("BQ_LOAD_TIMEOUT_SEC", "600"))
BQ_MAX_BAD_RECORDS = int(os.getenv("BQ_MAX_BAD_RECORDS", "0"))

SKIP_BAD_DOCS = os.getenv("SKIP_BAD_DOCS", "true").lower() in {"1", "true", "yes"}
MAX_BAD_DOC_IDS_LOG = int(os.getenv("MAX_BAD_DOC_IDS_LOG", "20"))

BQ_BISECT_ON_FAILURE = os.getenv("BQ_BISECT_ON_FAILURE", "true").lower() in {"1", "true", "yes"}
MAX_BISECT_DEPTH = int(os.getenv("MAX_BISECT_DEPTH", "25"))
MAX_BAD_LINES_LOG = int(os.getenv("MAX_BAD_LINES_LOG", "10"))

DEADLETTER_ENABLED = os.getenv("DEADLETTER_ENABLED", "true").lower() in {"1", "true", "yes"}
DEADLETTER_TABLE = os.getenv("DEADLETTER_TABLE", "_deadletter_bad_rows")
DEADLETTER_TRUNCATE_CHARS = int(os.getenv("DEADLETTER_TRUNCATE_CHARS", "200000"))

# For MERGE idempotency ordering
BQ_STAGE_ORDER_FIELD = os.getenv("BQ_STAGE_ORDER_FIELD", "etl_extracted_at")

# -----------------------------
# JSON-safety helpers (Temporal payloads)
# -----------------------------
def _json_safe(v: Any) -> Any:
    """
    Convert nested structures to JSON-serializable.
    Fixes: "Object of type datetime is not JSON serializable".
    """
    if v is None:
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            return v.isoformat()
        return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(v, (bytes, bytearray)):
        return base64.b64encode(bytes(v)).decode("ascii")
    if isinstance(v, dict):
        return {str(k): _json_safe(val) for k, val in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    return v


# -----------------------------
# Helpers: clients
# -----------------------------
def _mongo_client(mongo_uri: str):
    from pymongo import MongoClient  # type: ignore
    return MongoClient(mongo_uri)


def _bq_client():
    from google.cloud import bigquery  # type: ignore
    return bigquery.Client(project=BQ_PROJECT) if BQ_PROJECT else bigquery.Client()


def _ensure_dataset(client) -> None:
    from google.cloud import bigquery  # type: ignore
    from google.api_core.exceptions import NotFound  # type: ignore

    ds_id = f"{client.project}.{BQ_STAGING_DATASET}"
    try:
        client.get_dataset(ds_id)
        return
    except NotFound:
        ds = bigquery.Dataset(ds_id)
        ds.location = BQ_LOCATION
        client.create_dataset(ds)
        logger.info("Created dataset: %s", ds_id)


# -----------------------------
# Helpers: naming
# -----------------------------
def sanitize_base_name(collection: str) -> str:
    name = (collection or "").lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    if not re.match(r"^[a-zA-Z_]", name):
        name = f"t_{name}"
    return name


def staging_table_fq(collection: str, client_project: str) -> str:
    base = sanitize_base_name(collection)
    return f"{client_project}.{BQ_STAGING_DATASET}.{BQ_STAGING_PREFIX}{base}"


def deadletter_table_fq(client_project: str) -> str:
    return f"{client_project}.{BQ_STAGING_DATASET}.{DEADLETTER_TABLE}"


def _temp_table_fq(
    client_project: str,
    collection: str,
    *,
    start_ts: Optional[str],
    end_ts: Optional[str],
) -> str:
    base = sanitize_base_name(collection)
    info = activity.info()
    raw_key = f"{collection}|{start_ts}|{end_ts}|{info.workflow_id}|{info.workflow_run_id}|{info.activity_id}"
    h = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:10]
    table = f"{BQ_STAGING_PREFIX}{base}__load_{h}"
    return f"{client_project}.{BQ_STAGING_DATASET}.{table}"


# -----------------------------
# Helpers: time parsing
# -----------------------------
def _parse_iso_z(s: str) -> datetime:
    s = (s or "").strip()
    if not s:
        raise ValueError("timestamp is empty")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _to_mongo_naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


# -----------------------------
# Helpers: sanitation
# -----------------------------
_CONTROL_CHARS = "".join(map(chr, range(0, 32)))
_CONTROL_TRANS = str.maketrans({c: " " for c in _CONTROL_CHARS if c not in ("\t", "\n", "\r")})


def _clean_string(s: str) -> str:
    return (s or "").translate(_CONTROL_TRANS)


def _sanitize_value(v: Any) -> Any:
    if v is None:
        return None

    try:
        from bson import ObjectId  # type: ignore
        if isinstance(v, ObjectId):
            return str(v)
    except Exception:
        pass

    if isinstance(v, dict) and len(v) == 0:
        return None

    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        else:
            v = v.astimezone(timezone.utc)
        return v.isoformat().replace("+00:00", "Z")

    if isinstance(v, (bytes, bytearray)):
        return base64.b64encode(bytes(v)).decode("ascii")

    if isinstance(v, str):
        return _clean_string(v)

    if isinstance(v, (list, tuple)):
        return [_sanitize_value(x) for x in v]

    if isinstance(v, dict):
        return {str(k): _sanitize_value(val) for k, val in v.items()}

    return v


def _force_fields_to_string(doc: Dict[str, Any]) -> Dict[str, Any]:
    if not FORCE_STRING_FIELDS:
        return doc

    out = dict(doc)
    for f in FORCE_STRING_FIELDS:
        if f not in out:
            continue
        v = out[f]
        if v is None:
            continue
        if isinstance(v, (dict, list)):
            out[f] = json.dumps(v, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        elif not isinstance(v, str):
            out[f] = str(v)
    return out


def _prepare_doc_for_ndjson(doc: Dict[str, Any], *, etl_extracted_at: str) -> Dict[str, Any]:
    safe = {k: _sanitize_value(v) for k, v in doc.items()}
    safe = _force_fields_to_string(safe)

    _id = safe.get("_id")
    safe["_id"] = "" if _id is None else str(_id)

    # stable ordering field for MERGE comparisons
    safe["etl_extracted_at"] = etl_extracted_at
    return safe


def _is_object_json_line(line: str) -> bool:
    if not line or not line.strip():
        return False
    s = line.strip()
    if not (s.startswith("{") and s.endswith("}")):
        return False
    if s == "{}":
        return False
    return True


# -----------------------------
# Dead-letter (BigQuery)
# -----------------------------
def _ensure_deadletter_table(client) -> None:
    if not DEADLETTER_ENABLED:
        return

    from google.cloud import bigquery  # type: ignore
    from google.api_core.exceptions import NotFound  # type: ignore

    _ensure_dataset(client)
    table_fq = deadletter_table_fq(client.project)

    try:
        client.get_table(table_fq)
        return
    except NotFound:
        schema = [
            bigquery.SchemaField("etl_collection", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("stage", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("error", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("bad_line", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("etl_extracted_at", "TIMESTAMP", mode="REQUIRED"),
        ]
        table = bigquery.Table(table_fq, schema=schema)
        table = client.create_table(table)
        logger.info("Created deadletter table: %s", table.full_table_id)


def _truncate(s: str, n: int) -> str:
    if not s:
        return s
    return s if len(s) <= n else s[:n]


def _write_deadletter_rows(client, *, collection: str, rows: List[Dict[str, Any]]) -> None:
    if not DEADLETTER_ENABLED or not rows:
        return

    _ensure_deadletter_table(client)
    table_fq = deadletter_table_fq(client.project)
    errors = client.insert_rows_json(table_fq, rows)
    if errors:
        logger.warning("Deadletter insert had errors. table=%s errors=%s", table_fq, _truncate(str(errors), 5000))


def _deadletter_from_serialization_error(
    *,
    collection: str,
    _id: str,
    error: str,
    raw_doc: Dict[str, Any],
    etl_extracted_at: str,
) -> None:
    if not DEADLETTER_ENABLED:
        return
    client = _bq_client()
    try:
        safe = _prepare_doc_for_ndjson(raw_doc, etl_extracted_at=etl_extracted_at)
        line = json.dumps(safe, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    except Exception:
        line = None

    row = {
        "etl_collection": collection,
        "_id": _id or None,
        "stage": "serialization",
        "error": _truncate(error, 8000),
        "bad_line": _truncate(line or "", DEADLETTER_TRUNCATE_CHARS),
        "etl_extracted_at": etl_extracted_at,
    }
    _write_deadletter_rows(client, collection=collection, rows=[row])


def _deadletter_from_bq_bad_lines(*, collection: str, bad_lines: List[str], error: str) -> None:
    if not DEADLETTER_ENABLED or not bad_lines:
        return
    client = _bq_client()

    rows: List[Dict[str, Any]] = []
    nowz = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    for line in bad_lines:
        _id = None
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                _id = str(parsed.get("_id") or "") or None
        except Exception:
            _id = None

        rows.append(
            {
                "etl_collection": collection,
                "_id": _id,
                "stage": "bq_load",
                "error": _truncate(error, 8000),
                "bad_line": _truncate(line or "", DEADLETTER_TRUNCATE_CHARS),
                "etl_extracted_at": nowz,
            }
        )

    _write_deadletter_rows(client, collection=collection, rows=rows)


# -----------------------------
# Docs -> NDJSON
# -----------------------------
def _docs_to_ndjson_lines(
    docs: List[Dict[str, Any]],
    *,
    collection: str,
    skip_bad: bool,
    etl_extracted_at: str,
) -> Tuple[List[str], int, List[str]]:
    lines: List[str] = []
    skipped = 0
    bad_ids: List[str] = []

    for i, d in enumerate(docs):
        _id_guess = ""
        try:
            safe = _prepare_doc_for_ndjson(d, etl_extracted_at=etl_extracted_at)
            _id_guess = str(safe.get("_id", ""))

            line = json.dumps(safe, ensure_ascii=True, separators=(",", ":"), allow_nan=False)

            if not _is_object_json_line(line):
                raise ValueError("Serialized JSON line is not a non-empty object")

            parsed = json.loads(line)
            if not isinstance(parsed, dict) or len(parsed) == 0:
                raise ValueError("JSON parsed but not a non-empty object")

            lines.append(line)

        except Exception as e:
            skipped += 1
            if len(bad_ids) < MAX_BAD_DOC_IDS_LOG:
                bad_ids.append(_id_guess or "")

            _deadletter_from_serialization_error(
                collection=collection,
                _id=_id_guess,
                error=str(e),
                raw_doc=d,
                etl_extracted_at=etl_extracted_at,
            )

            if not skip_bad:
                logger.error("Bad doc idx=%d _id=%s err=%s", i, _id_guess, e)
                raise
            logger.warning("Skipping bad doc idx=%d _id=%s err=%s", i, _id_guess, e)

    return lines, skipped, bad_ids


# -----------------------------
# BQ load + MERGE (idempotency + schema drift)
# -----------------------------
def _table_exists(client, table_fq: str) -> bool:
    from google.api_core.exceptions import NotFound  # type: ignore
    try:
        client.get_table(table_fq)
        return True
    except NotFound:
        return False


def _load_lines_to_bq_once(client, table_fq: str, lines: List[str]) -> int:
    if not lines:
        return 0

    from google.cloud import bigquery  # type: ignore

    exists = _table_exists(client, table_fq)

    payload = ("\n".join(lines) + "\n").encode("utf-8")
    bio = BytesIO(payload)

    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        create_disposition=(
            bigquery.CreateDisposition.CREATE_IF_NEEDED if not exists else bigquery.CreateDisposition.CREATE_NEVER
        ),
        autodetect=(not exists),
        # NOTE: schema_update_options only applies on load jobs into an existing table.
        # Since we load into TEMP first (usually new), drift is learned there.
        ignore_unknown_values=True,
        max_bad_records=BQ_MAX_BAD_RECORDS,
    )

    job = client.load_table_from_file(bio, table_fq, job_config=job_config, location=BQ_LOCATION)
    res = job.result(timeout=BQ_LOAD_TIMEOUT_SEC)
    return int(getattr(res, "output_rows", 0) or 0)


def _bisect_load_lines_to_bq(
    client,
    table_fq: str,
    lines: List[str],
    *,
    collection: str,
    depth: int = 0,
) -> Tuple[int, int, List[str]]:
    if not lines:
        return 0, 0, []

    try:
        rows = _load_lines_to_bq_once(client, table_fq, lines)
        return rows, 0, []
    except Exception as e:
        if len(lines) == 1 or depth >= MAX_BISECT_DEPTH:
            bad_line = lines[0] if lines else ""
            _deadletter_from_bq_bad_lines(collection=collection, bad_lines=[bad_line], error=str(e))
            sample = (bad_line[:200] if bad_line else "")
            return 0, len(lines), [sample]

        mid = len(lines) // 2
        left = lines[:mid]
        right = lines[mid:]

        l_rows, l_bad, l_samples = _bisect_load_lines_to_bq(
            client, table_fq, left, collection=collection, depth=depth + 1
        )
        r_rows, r_bad, r_samples = _bisect_load_lines_to_bq(
            client, table_fq, right, collection=collection, depth=depth + 1
        )

        samples = (l_samples + r_samples)[:MAX_BAD_LINES_LOG]
        return l_rows + r_rows, l_bad + r_bad, samples


def _bq_type_sql(field) -> Optional[str]:
    """
    Convert a BigQuery SchemaField into a SQL type string for ALTER TABLE ADD COLUMN.

    Supports common scalar types + REPEATED scalar arrays.
    Skips RECORD/STRUCT to avoid unsafe DDL generation.
    """
    t = (field.field_type or "").upper()
    mode = (field.mode or "NULLABLE").upper()

    if t == "RECORD":
        return None  # not safely auto-generated here

    # scalar type
    scalar = t

    if mode == "REPEATED":
        return f"ARRAY<{scalar}>"
    return scalar


def _ensure_target_schema_from_temp(client, *, temp_fq: str, target_fq: str) -> None:
    """
    Schema drift handling:
      - add missing columns present in temp but absent in target
      - skip RECORD/STRUCT adds (warn)
      - do not attempt type changes
    """
    from google.cloud import bigquery  # type: ignore

    temp_tbl = client.get_table(temp_fq)
    tgt_tbl = client.get_table(target_fq)

    tgt_cols = {f.name: f for f in tgt_tbl.schema}
    adds: List[Tuple[str, str]] = []

    for f in temp_tbl.schema:
        if f.name in tgt_cols:
            # type mismatch: warn only (don't mutate)
            if (tgt_cols[f.name].field_type or "").upper() != (f.field_type or "").upper():
                logger.warning(
                    "Schema drift type mismatch: col=%s target=%s temp=%s (skipping)",
                    f.name,
                    tgt_cols[f.name].field_type,
                    f.field_type,
                )
            continue

        sql_type = _bq_type_sql(f)
        if not sql_type:
            logger.warning("Schema drift: cannot auto-add complex field %s type=%s mode=%s", f.name, f.field_type, f.mode)
            continue

        adds.append((f.name, sql_type))

    if not adds:
        return

    for col, typ in adds:
        ddl = f"ALTER TABLE `{target_fq}` ADD COLUMN IF NOT EXISTS `{col}` {typ}"
        client.query(ddl, location=BQ_LOCATION, job_config=bigquery.QueryJobConfig()).result()


def _merge_temp_into_target(client, *, temp_fq: str, target_fq: str) -> None:
    """
    True idempotency:
      - keyed on _id
      - keep row with greatest BQ_STAGE_ORDER_FIELD (default: etl_extracted_at)
    """
    from google.cloud import bigquery  # type: ignore

    temp_table = client.get_table(temp_fq)
    cols = [f.name for f in temp_table.schema]

    if "_id" not in cols:
        raise RuntimeError(f"Temp table has no _id column: {temp_fq}")

    order_field = BQ_STAGE_ORDER_FIELD if BQ_STAGE_ORDER_FIELD in cols else "etl_extracted_at"
    if order_field not in cols:
        order_field = "_id"

    # Ensure target has any new columns before MERGE
    _ensure_target_schema_from_temp(client, temp_fq=temp_fq, target_fq=target_fq)

    set_clause = ",\n    ".join([f"T.`{c}` = S.`{c}`" for c in cols if c != "_id"])
    insert_cols = ", ".join([f"`{c}`" for c in cols])
    insert_vals = ", ".join([f"S.`{c}`" for c in cols])

    cond = f"S.`{order_field}` >= T.`{order_field}`"

    sql = f"""
    MERGE `{target_fq}` T
    USING `{temp_fq}` S
    ON T._id = S._id
    WHEN MATCHED AND ({cond}) THEN
      UPDATE SET
        {set_clause}
    WHEN NOT MATCHED THEN
      INSERT ({insert_cols})
      VALUES ({insert_vals})
    """

    job = client.query(sql, location=BQ_LOCATION, job_config=bigquery.QueryJobConfig())
    job.result(timeout=1200)


def _upsert_ndjson_lines_to_bq(
    *,
    collection: str,
    target_fq: str,
    temp_fq: str,
    lines: List[str],
) -> Tuple[int, int, List[str]]:
    client = _bq_client()
    _ensure_dataset(client)

    loaded_rows = 0
    bad_lines = 0
    bad_samples: List[str] = []

    # Load into temp
    if not BQ_BISECT_ON_FAILURE:
        loaded_rows = _load_lines_to_bq_once(client, temp_fq, lines)
    else:
        loaded_rows, bad_lines, bad_samples = _bisect_load_lines_to_bq(client, temp_fq, lines, collection=collection)

    # Ensure target exists
    if not _table_exists(client, target_fq):
        copy_job = client.copy_table(temp_fq, target_fq, location=BQ_LOCATION)
        copy_job.result(timeout=1200)
    else:
        _merge_temp_into_target(client, temp_fq=temp_fq, target_fq=target_fq)

    # Drop temp
    try:
        client.delete_table(temp_fq, not_found_ok=True)
    except Exception as e:
        logger.warning("Failed to delete temp table %s err=%s", temp_fq, e)

    return loaded_rows, bad_lines, bad_samples


# -----------------------------
# Activities: config + discovery
# -----------------------------
def _validate_required(cfg: Dict[str, Any]) -> None:
    required = ["mongo_uri", "db"]
    missing = [k for k in required if not cfg.get(k)]
    if missing:
        raise ValueError(f"Missing required config keys: {', '.join(missing)}")


@activity.defn(name="build_mongo_config")
def build_mongo_config() -> Dict[str, Any]:
    default_include = ",".join(
        [
            "api_logs",
            "bill_payment_validation_items",
            "bill_payment_transaction_items",
            "incoming_api_request_items",
            "activity_logs",
            "transactional_outboxes",
        ]
    )

    cfg = {
        "mongo_uri": os.getenv("MONGO_URI"),
        "db": os.getenv("MONGO_DB"),
        "date_field": os.getenv("DATE_FIELD", DEFAULT_DATE_FIELD),
        "collection_include": os.getenv("COLLECTION_INCLUDE", default_include),
        "collection_exclude": os.getenv("COLLECTION_EXCLUDE", ""),
        "time_field": os.getenv("TIME_FIELD", ""),
        "max_months": os.getenv("MAX_MONTHS"),
    }
    _validate_required(cfg)
    return cfg


@activity.defn(name="list_mongo_collections")
def list_mongo_collections(config: Dict[str, Any]) -> List[str]:
    _validate_required(config)
    client = _mongo_client(config["mongo_uri"])
    try:
        db = client[config["db"]]
        return db.list_collection_names()
    finally:
        client.close()


@activity.defn(name="get_earliest_doc_date")
def get_earliest_doc_date(config: Dict[str, Any]) -> Optional[str]:
    _validate_required(config)
    collection = config.get("collection")
    if not collection:
        raise ValueError("Config must include 'collection'")

    date_field = str(config.get("date_field") or DEFAULT_DATE_FIELD)

    client = _mongo_client(config["mongo_uri"])
    try:
        coll = client[config["db"]][collection]
        cursor = coll.find({date_field: {"$exists": True}}).sort(date_field, 1).limit(1)
        for d in cursor:
            val = d.get(date_field)
            if isinstance(val, datetime):
                return val.replace(tzinfo=None).isoformat()
        return None
    finally:
        client.close()


# -----------------------------
# Activity: month window -> BQ staging (idempotent upsert)
# -----------------------------
@activity.defn(name="mongo_month_to_bq_staging")
def mongo_month_to_bq_staging(
    year: int,
    month: int,
    config: Dict[str, Any],
    start_ts: Optional[str] = None,
    end_ts: Optional[str] = None,
) -> Dict[str, Any]:
    _validate_required(config)
    collection = config.get("collection")
    if not collection:
        raise ValueError("Config must include 'collection'")

    date_field = str(config.get("date_field") or DEFAULT_DATE_FIELD)

    if start_ts and end_ts:
        start_aware = _parse_iso_z(start_ts)
        end_aware = _parse_iso_z(end_ts)
        start = _to_mongo_naive_utc(start_aware)
        end = _to_mongo_naive_utc(end_aware)
        now_utc_for_eligibility = end_aware  # freeze eligibility cutoff at window boundary
    else:
        start = datetime(year, month, 1)
        end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
        now_utc_for_eligibility = datetime.now(timezone.utc)

    # ✅ eligibility: pending>24h uses createdAt (eligibility.py)
    extra_query = extra_query_for_collection(collection, now_utc=now_utc_for_eligibility)
    base_query: Dict[str, Any] = {date_field: {"$gte": start, "$lt": end}}
    query: Dict[str, Any] = {"$and": [base_query, extra_query]} if extra_query else base_query

    mongo_uri = config["mongo_uri"]
    db_name = config["db"]

    mclient = _mongo_client(mongo_uri)
    try:
        coll = mclient[db_name][collection]

        total = int(coll.count_documents(query))
        if total == 0:
            return {
                "collection": collection,
                "year": year,
                "month": month,
                "mongo_count": 0,
                "bq_loaded": 0,
                "bq_skipped_bad_docs": 0,
                "bq_dropped_bad_lines": 0,
                "table_fq": None,
                "note": "No eligible docs in window",
                "start_ts": start_ts,
                "end_ts": end_ts,
                "date_field": date_field,
                # ✅ JSON-safe for Temporal
                "extra_query": _json_safe(extra_query),
                "deadletter_enabled": bool(DEADLETTER_ENABLED),
            }

        bq = _bq_client()
        _ensure_dataset(bq)

        target_fq = staging_table_fq(collection, bq.project)
        temp_fq = _temp_table_fq(bq.project, collection, start_ts=start_ts, end_ts=end_ts)

        if DEADLETTER_ENABLED:
            try:
                _ensure_deadletter_table(bq)
            except Exception as e:
                logger.warning("Deadletter ensure failed (continuing). err=%s", e)

        loaded_total = 0
        skipped_bad_docs_total = 0
        dropped_bad_lines_total = 0
        bad_doc_ids_sample: List[str] = []
        bad_line_prefixes_sample: List[str] = []

        etl_extracted_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        batch: List[Dict[str, Any]] = []
        cursor = coll.find(query, batch_size=MONGO_FETCH_BATCH)

        def _flush(docs: List[Dict[str, Any]]) -> int:
            nonlocal skipped_bad_docs_total, dropped_bad_lines_total
            nonlocal bad_doc_ids_sample, bad_line_prefixes_sample, loaded_total

            if not docs:
                return 0

            lines, skipped_bad_docs, bad_ids = _docs_to_ndjson_lines(
                docs,
                collection=collection,
                skip_bad=SKIP_BAD_DOCS,
                etl_extracted_at=etl_extracted_at,
            )
            skipped_bad_docs_total += int(skipped_bad_docs)

            for bid in bad_ids:
                if len(bad_doc_ids_sample) < MAX_BAD_DOC_IDS_LOG:
                    bad_doc_ids_sample.append(bid)

            if not lines:
                return 0

            rows, bad_lines, bad_line_samples = _upsert_ndjson_lines_to_bq(
                collection=collection,
                target_fq=target_fq,
                temp_fq=temp_fq,
                lines=lines,
            )
            dropped_bad_lines_total += int(bad_lines)

            for s in bad_line_samples:
                if len(bad_line_prefixes_sample) < MAX_BAD_LINES_LOG:
                    bad_line_prefixes_sample.append(s)

            return int(rows)

        for doc in cursor:
            if "_id" in doc:
                doc["_id"] = str(doc["_id"])
            batch.append(doc)

            if len(batch) >= MONGO_FETCH_BATCH:
                loaded_total += _flush(batch)
                batch = []

        if batch:
            loaded_total += _flush(batch)

        note = None
        if loaded_total == 0 and (skipped_bad_docs_total > 0 or dropped_bad_lines_total > 0):
            note = "All docs/lines in this window were rejected. Check deadletter table."

        return {
            "collection": collection,
            "year": year,
            "month": month,
            "mongo_count": total,
            "bq_loaded": loaded_total,
            "bq_skipped_bad_docs": skipped_bad_docs_total,
            "bq_dropped_bad_lines": dropped_bad_lines_total,
            "bad_doc_ids_sample": bad_doc_ids_sample,
            "bad_line_prefixes_sample": bad_line_prefixes_sample,
            "table_fq": target_fq,
            "date_field": date_field,
            # ✅ JSON-safe for Temporal
            "extra_query": _json_safe(extra_query),
            "skip_bad_docs": bool(SKIP_BAD_DOCS),
            "bq_bisect_on_failure": bool(BQ_BISECT_ON_FAILURE),
            "deadletter_enabled": bool(DEADLETTER_ENABLED),
            "deadletter_table_fq": deadletter_table_fq(bq.project) if DEADLETTER_ENABLED else None,
            "etl_extracted_at": etl_extracted_at,
            "start_ts": start_ts,
            "end_ts": end_ts,
            **({"note": note} if note else {}),
        }

    finally:
        mclient.close()
