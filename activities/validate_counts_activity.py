# activities/validate_counts_activity.py
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from temporalio import activity
from common.cutoff import parse_iso_z
from common.eligibility import extra_query_for_collection  # ✅ single source of truth

logger = logging.getLogger("etl_validate")
logger.setLevel(logging.INFO)

BQ_PROJECT = os.getenv("BQ_PROJECT")
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")

BQ_STAGING_DATASET = os.getenv("BQ_STAGING_DATASET", "accelerate_db")
BQ_STAGING_PREFIX = os.getenv("BQ_STAGING_PREFIX", "stg_")

ORDER_FIELD_PREFERENCE = [
    os.getenv("BQ_STAGE_ORDER_FIELD", "etl_extracted_at"),
    "etl_extracted_at",
    "updatedAt",
    "createdAt",
    "_PARTITIONTIME",
]

TIME_FIELD_FALLBACKS = ["updatedAt", "createdAt", "etl_extracted_at"]


def _ensure_dict(cfg: Union[Dict[str, Any], str, None], name: str) -> Dict[str, Any]:
    if cfg is None:
        return {}
    if isinstance(cfg, dict):
        return cfg
    if isinstance(cfg, str):
        s = cfg.strip()
        if s.startswith("{") and s.endswith("}"):
            parsed = json.loads(s)
            if not isinstance(parsed, dict):
                raise TypeError(f"{name} JSON must decode to dict, got {type(parsed)}")
            return parsed
        raise TypeError(f"{name} must be a dict or JSON object string; got plain str")
    raise TypeError(f"{name} must be a dict or JSON string; got {type(cfg)}")


def _validate_required(cfg: Dict[str, Any]) -> None:
    required = ["mongo_uri", "db"]
    missing = [k for k in required if not cfg.get(k)]
    if missing:
        raise ValueError(f"Missing required config keys: {', '.join(missing)}")


def _mongo_client(mongo_uri: str):
    from pymongo import MongoClient  # type: ignore
    return MongoClient(mongo_uri)


def _bq_client():
    from google.cloud import bigquery  # type: ignore
    return bigquery.Client(project=BQ_PROJECT) if BQ_PROJECT else bigquery.Client()


def sanitize_base_name(collection: str) -> str:
    name = (collection or "").lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    if not re.match(r"^[a-zA-Z_]", name):
        name = f"t_{name}"
    return name


def _table_exists(client, table_fq: str) -> bool:
    from google.api_core.exceptions import NotFound  # type: ignore
    try:
        client.get_table(table_fq)
        return True
    except NotFound:
        return False


def _get_columns_with_types(client, dataset: str, table_name: str) -> List[Tuple[str, str]]:
    project = client.project
    sql = f"""
    SELECT column_name, data_type
    FROM `{project}.{dataset}.INFORMATION_SCHEMA.COLUMNS`
    WHERE table_name = @t
    """
    from google.cloud import bigquery  # type: ignore
    job = client.query(
        sql,
        location=BQ_LOCATION,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("t", "STRING", table_name)]
        ),
    )
    return [(row["column_name"], row["data_type"]) for row in job]


def _epoch_int_to_timestamp_sql(expr: str) -> str:
    return f"""
    (
      CASE
        WHEN {expr} IS NULL THEN NULL
        WHEN {expr} < 0 THEN NULL
        WHEN {expr} >= 100000000000000000 THEN SAFE.TIMESTAMP_MICROS(DIV({expr}, 1000))
        WHEN {expr} >= 100000000000000 THEN SAFE.TIMESTAMP_MICROS({expr})
        WHEN {expr} >= 100000000000 THEN SAFE.TIMESTAMP_MILLIS({expr})
        ELSE SAFE.TIMESTAMP_SECONDS({expr})
      END
    )
    """.strip()


def _to_ts_expr(alias: str, col: str, dtype: str) -> str:
    raw = f"{alias}.`{col}`"
    t = (dtype or "").upper()
    if t == "TIMESTAMP":
        return raw
    if t == "DATETIME":
        return f"TIMESTAMP({raw})"
    if t in ("INT64", "INTEGER"):
        return _epoch_int_to_timestamp_sql(raw)
    if t == "STRING":
        return f"SAFE.TIMESTAMP({raw})"
    return f"SAFE.TIMESTAMP(CAST({raw} AS STRING))"


def _pick_existing_field(cols: List[str], preferred: List[str]) -> Optional[str]:
    s = set(cols)
    for f in preferred:
        if f in s:
            return f
    return None


def _mongo_count_in_window(
    collection: str,
    mongo_uri: str,
    db: str,
    start_ts: str,
    end_ts: str,
    date_field: str,
) -> int:
    """
    Mongo count of eligible docs in [start,end).

    - eligibility uses createdAt for pending aging (in eligibility.py)
    - freeze eligibility "now" at end_ts to make it stable
    """
    start = parse_iso_z(start_ts).replace(tzinfo=None)
    end = parse_iso_z(end_ts).replace(tzinfo=None)
    end_utc = parse_iso_z(end_ts)

    eligibility = extra_query_for_collection(collection, now_utc=end_utc)

    base_filter: Dict[str, Any] = {date_field: {"$gte": start, "$lt": end}}
    query: Dict[str, Any] = {"$and": [base_filter, eligibility]} if eligibility else base_filter

    client = _mongo_client(mongo_uri)
    try:
        coll = client[db][collection]
        return int(coll.count_documents(query))
    finally:
        client.close()


def _bq_latest_per_id_count_in_window(
    raw_collection: str,
    start_ts: str,
    end_ts: str,
    time_field: str,
) -> Dict[str, Any]:
    client = _bq_client()
    project = client.project

    base = sanitize_base_name(raw_collection)
    table_name = f"{BQ_STAGING_PREFIX}{base}"
    table_fq = f"{project}.{BQ_STAGING_DATASET}.{table_name}"

    if not _table_exists(client, table_fq):
        return {
            "count": 0,
            "table_fq": table_fq,
            "note": f"staging table not found: {table_fq} (raw_collection={raw_collection})",
            "exists": False,
        }

    cols_types = _get_columns_with_types(client, BQ_STAGING_DATASET, table_name)
    col_names = [c for c, _ in cols_types]
    dtype_map = {c: t for c, t in cols_types}

    if "_id" not in dtype_map:
        return {
            "count": 0,
            "table_fq": table_fq,
            "note": f"staging table has no _id column: {table_fq}",
            "exists": False,
        }

    order_field = _pick_existing_field(col_names, ORDER_FIELD_PREFERENCE) or "_id"
    tf = time_field if time_field in dtype_map else _pick_existing_field(col_names, TIME_FIELD_FALLBACKS)
    if not tf:
        return {
            "count": 0,
            "table_fq": table_fq,
            "note": f"no usable time_field in staging table: {table_fq} (asked={time_field})",
            "exists": True,
            "order_field": order_field,
        }

    tf_expr = _to_ts_expr("S", tf, dtype_map.get(tf, "STRING"))

    from google.cloud import bigquery  # type: ignore
    start = parse_iso_z(start_ts)
    end = parse_iso_z(end_ts)

    sql = f"""
    WITH windowed AS (
      SELECT S.*
      FROM `{table_fq}` AS S
      WHERE {tf_expr} >= @start
        AND {tf_expr} <  @end
    ),
    latest_in_window AS (
      SELECT * EXCEPT(rn)
      FROM (
        SELECT
          W.*,
          ROW_NUMBER() OVER (PARTITION BY W._id ORDER BY W.`{order_field}` DESC) AS rn
        FROM windowed AS W
      )
      WHERE rn = 1
    )
    SELECT COUNT(*) AS cnt
    FROM latest_in_window
    """

    job = client.query(
        sql,
        location=BQ_LOCATION,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("start", "TIMESTAMP", start),
                bigquery.ScalarQueryParameter("end", "TIMESTAMP", end),
            ]
        ),
    )

    cnt = int(list(job.result())[0]["cnt"])
    return {
        "count": cnt,
        "table_fq": table_fq,
        "exists": True,
        "order_field": order_field,
        "time_field_used": tf,
    }


@activity.defn(name="validate_mongo_vs_bq_counts")
def validate_mongo_vs_bq_counts(
    mongo_config: Union[Dict[str, Any], str],
    collections: List[str],
    start_ts: str,
    end_ts: str,
    date_field: str = "updatedAt",
    time_field: str = "updatedAt",
) -> Dict[str, Any]:
    mongo_config = _ensure_dict(mongo_config, "mongo_config")
    _validate_required(mongo_config)

    if isinstance(collections, str):
        collections = [c.strip() for c in collections.split(",") if c.strip()]
    if not isinstance(collections, list) or not all(isinstance(c, str) for c in collections):
        raise TypeError(f"collections must be List[str], got {type(collections)}")

    mongo_uri = str(mongo_config["mongo_uri"])
    db = str(mongo_config["db"])

    report: Dict[str, Any] = {
        "start_ts": start_ts,
        "end_ts": end_ts,
        "date_field": date_field,
        "time_field": time_field,
        "collections_count": len(collections),
        "matches": [],
        "mismatches": [],
        "missing_staging_tables": [],
        "ok": True,
        "bq_dataset": BQ_STAGING_DATASET,
        "bq_prefix": BQ_STAGING_PREFIX,
    }

    for c in collections:
        m = _mongo_count_in_window(c, mongo_uri, db, start_ts, end_ts, date_field)
        bq_res = _bq_latest_per_id_count_in_window(c, start_ts, end_ts, time_field)

        b = int(bq_res["count"])
        exists = bool(bq_res.get("exists", True))

        delta = b - m
        pct_delta = (delta / m) * 100.0 if m > 0 else (0.0 if b == 0 else 100.0)

        item: Dict[str, Any] = {
            "collection": c,
            "mongo_count": m,
            "bq_count": b,
            "delta": delta,
            "pct_delta": pct_delta,
            "table_fq": bq_res.get("table_fq"),
        }
        if "note" in bq_res:
            item["note"] = bq_res["note"]
        if "order_field" in bq_res:
            item["order_field"] = bq_res["order_field"]
        if "time_field_used" in bq_res:
            item["time_field_used"] = bq_res["time_field_used"]

        if not exists:
            if m != 0:
                report["missing_staging_tables"].append(item)
                report["ok"] = False
            else:
                report["matches"].append(item)
            continue

        if m == b:
            report["matches"].append(item)
        else:
            report["mismatches"].append(item)
            report["ok"] = False

    return report
