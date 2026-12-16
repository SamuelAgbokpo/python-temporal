# activities/mongo_to_bq_stream_activity.py
from __future__ import annotations

import os
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from temporalio import activity

logger = logging.getLogger("etl_mongo_stream")
logger.setLevel(logging.INFO)

BQ_PROJECT = os.getenv("BQ_PROJECT")  # optional
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")
BQ_STAGING_DATASET = os.getenv("BQ_STAGING_DATASET", "mongo_staging")


# ----------------------------
# Helpers
# ----------------------------
def _now_iso_z() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso_z(ts: str) -> datetime:
    """
    Parses RFC3339 like '2025-12-10T11:52:19Z' into aware UTC datetime.
    """
    s = (ts or "").strip()
    if not s:
        raise ValueError("timestamp is empty")
    # normalize Z -> +00:00 for fromisoformat
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def _ensure_dict(cfg: Any, name: str) -> Dict[str, Any]:
    """
    Accept dict or JSON object string. Fail loudly otherwise.
    """
    if isinstance(cfg, dict):
        return cfg
    if isinstance(cfg, str):
        s = cfg.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                parsed = json.loads(s)
            except json.JSONDecodeError as e:
                raise ValueError(f"{name} is JSON-like but failed to parse: {e}") from e
            if not isinstance(parsed, dict):
                raise TypeError(f"{name} JSON must decode to dict, got {type(parsed)}")
            return parsed
        raise TypeError(f"{name} must be dict or JSON object string; got plain str")
    raise TypeError(f"{name} must be dict or JSON object string; got {type(cfg)}")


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


def _sanitize_table_name(raw: str) -> str:
    name = (raw or "").lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    if not re.match(r"^[a-zA-Z_]", name):
        name = f"t_{name}"
    return name


def _ensure_dataset(client, dataset: str) -> None:
    from google.api_core.exceptions import NotFound  # type: ignore
    from google.cloud import bigquery  # type: ignore

    ds_id = f"{client.project}.{dataset}"
    try:
        client.get_dataset(ds_id)
        return
    except NotFound:
        ds = bigquery.Dataset(ds_id)
        ds.location = BQ_LOCATION
        client.create_dataset(ds)
        logger.info("Created dataset: %s", ds_id)


def _ensure_staging_table(client, table_fq: str, time_field: str) -> None:
    """
    Creates a simple staging table if missing.

    Schema:
      _id STRING (REQUIRED)
      payload JSON
      etl_run_id STRING
      etl_window_start TIMESTAMP
      etl_window_end   TIMESTAMP
      etl_ingested_at  TIMESTAMP
      <time_field> TIMESTAMP (optional)
    """
    from google.api_core.exceptions import NotFound  # type: ignore
    from google.cloud import bigquery  # type: ignore

    try:
        client.get_table(table_fq)
        return
    except NotFound:
        pass

    schema = [
        bigquery.SchemaField("_id", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("payload", "JSON", mode="NULLABLE"),
        bigquery.SchemaField("etl_run_id", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("etl_window_start", "TIMESTAMP", mode="REQUIRED"),
        bigquery.SchemaField("etl_window_end", "TIMESTAMP", mode="REQUIRED"),
        bigquery.SchemaField("etl_ingested_at", "TIMESTAMP", mode="REQUIRED"),
    ]

    if time_field and time_field not in {"_id", "payload", "etl_run_id", "etl_window_start", "etl_window_end", "etl_ingested_at"}:
        schema.append(bigquery.SchemaField(time_field, "TIMESTAMP", mode="NULLABLE"))

    table = bigquery.Table(table_fq, schema=schema)
    client.create_table(table)
    logger.info("Created staging table %s", table_fq)


def _json_default(o: Any):
    # Handles ObjectId, datetime, Decimal, etc.
    if isinstance(o, datetime):
        return o.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if hasattr(o, "isoformat"):
        return o.isoformat()
    return str(o)


def _to_bq_row(doc: Dict[str, Any], time_field: str) -> Dict[str, Any]:
    """
    Converts Mongo doc to a BigQuery-friendly row:
      - _id -> STRING
      - payload -> JSON-safe dict
      - optional time_field -> RFC3339 string (BQ TIMESTAMP accepts it)
    """
    _id_val = doc.get("_id")
    _id_str = "" if _id_val is None else str(_id_val)

    payload = json.loads(json.dumps(doc, default=_json_default))

    row: Dict[str, Any] = {
        "_id": _id_str,
        "payload": payload,
    }

    if time_field:
        v = doc.get(time_field)
        if isinstance(v, datetime):
            row[time_field] = v.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        elif v is not None:
            # allow string/int-ish values; merge step will SAFE-cast if needed
            row[time_field] = str(v)

    return row


# ----------------------------
# Activity (POSitional-safe)
# ----------------------------
@activity.defn(name="stream_collection_window_to_bq_staging")
def stream_collection_window_to_bq_staging(
    mongo_config: Any,
    collection: str,
    start_ts: str,
    end_ts: str,
    date_field: str,
    bq_time_field: str,
    run_id: str,
    batch_size: int = 500,
) -> Dict[str, Any]:
    """
    Streams docs in [start_ts, end_ts) from Mongo into BigQuery staging.

    IMPORTANT:
    - This activity is intentionally positional-argument-friendly (no keyword-only args),
      to avoid Temporal "Activity cannot have keyword-only arguments" issues.
    """
    cfg = _ensure_dict(mongo_config, "mongo_config")
    _validate_required(cfg)

    mongo_uri = str(cfg["mongo_uri"])
    db = str(cfg["db"])

    # Parse window (Mongo compares naive; we convert to naive UTC)
    start_dt = _parse_iso_z(start_ts).replace(tzinfo=None)
    end_dt = _parse_iso_z(end_ts).replace(tzinfo=None)

    # BigQuery
    bq = _bq_client()
    project = bq.project

    _ensure_dataset(bq, BQ_STAGING_DATASET)

    base = _sanitize_table_name(collection)
    staging_table_fq = f"{project}.{BQ_STAGING_DATASET}.stg_{base}"
    _ensure_staging_table(bq, staging_table_fq, bq_time_field)

    ingested_at = _now_iso_z()

    client = _mongo_client(mongo_uri)
    total = 0
    inserted_ok = 0
    insert_errors = 0

    # Using unordered batching (fast). If you need determinism, add sort on date_field.
    try:
        coll = client[db][collection]
        query = {date_field: {"$gte": start_dt, "$lt": end_dt}}
        cursor = coll.find(query)

        batch: List[Dict[str, Any]] = []

        def _flush(rows: List[Dict[str, Any]]) -> None:
            nonlocal inserted_ok, insert_errors
            if not rows:
                return
            errs = bq.insert_rows_json(staging_table_fq, rows)
            if errs:
                # errs is list of row errors; not fatal, but we track
                insert_errors += len(errs)
                logger.warning("BQ insert errors table=%s sample=%s", staging_table_fq, errs[:3])
            else:
                inserted_ok += len(rows)

        for doc in cursor:
            total += 1
            row = _to_bq_row(doc, bq_time_field)

            # etl fields (BQ TIMESTAMP accepts RFC3339 strings)
            row["etl_run_id"] = run_id
            row["etl_window_start"] = start_ts
            row["etl_window_end"] = end_ts
            row["etl_ingested_at"] = ingested_at

            batch.append(row)

            if len(batch) >= int(batch_size):
                _flush(batch)
                batch.clear()

        if batch:
            _flush(batch)
            batch.clear()

    finally:
        client.close()

    return {
        "collection": collection,
        "staging_table": staging_table_fq,
        "window": [start_ts, end_ts],
        "date_field": date_field,
        "bq_time_field": bq_time_field,
        "run_id": run_id,
        "mongo_matched": total,
        "bq_inserted_ok": inserted_ok,
        "bq_insert_errors": insert_errors,
        "ok": insert_errors == 0,
    }
