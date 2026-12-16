# activities/mongo_delete_activity.py
from __future__ import annotations

import os
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from temporalio import activity
from pymongo import MongoClient  # type: ignore

from common.eligibility import extra_query_for_collection  # ✅ single source of truth

logger = logging.getLogger("etl_mongo_delete")
logger.setLevel(logging.INFO)

BQ_PROJECT = os.getenv("BQ_PROJECT")  # optional
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")
BQ_STAGING_DATASET = os.getenv("BQ_STAGING_DATASET", "accelerate_db")

DEADLETTER_ENABLED = os.getenv("DEADLETTER_ENABLED", "true").lower() in {"1", "true", "yes"}
DEADLETTER_TABLE = os.getenv("DEADLETTER_TABLE", "_deadletter_bad_rows")


def _mongo_client() -> MongoClient:
    mongo_uri = os.getenv("MONGO_URI")
    if not mongo_uri:
        raise ValueError("MONGO_URI not set")
    return MongoClient(mongo_uri)


def _bq_client():
    from google.cloud import bigquery  # type: ignore
    return bigquery.Client(project=BQ_PROJECT) if BQ_PROJECT else bigquery.Client()


def _deadletter_table_fq(project: str) -> str:
    return f"{project}.{BQ_STAGING_DATASET}.{DEADLETTER_TABLE}"


@activity.defn(name="get_deadletter_count_for_collection")
def get_deadletter_count_for_collection(collection: str) -> Dict[str, Any]:
    if not DEADLETTER_ENABLED:
        return {"collection": collection, "deadletter_enabled": False, "deadletter_count": 0}

    client = _bq_client()
    project = client.project
    table_fq = _deadletter_table_fq(project)

    from google.api_core.exceptions import NotFound  # type: ignore
    try:
        client.get_table(table_fq)
    except NotFound:
        return {
            "collection": collection,
            "deadletter_enabled": True,
            "deadletter_count": 0,
            "note": f"deadletter table not found: {table_fq}",
        }

    sql = f"""
    SELECT COUNT(*) AS cnt
    FROM `{table_fq}`
    WHERE etl_collection = @coll
    """

    from google.cloud import bigquery  # type: ignore
    job = client.query(
        sql,
        location=BQ_LOCATION,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("coll", "STRING", collection)]
        ),
    )
    rows = list(job.result())
    cnt = int(rows[0]["cnt"] or 0) if rows else 0

    return {
        "collection": collection,
        "deadletter_enabled": True,
        "deadletter_count": cnt,
        "deadletter_table_fq": table_fq,
    }


@activity.defn(name="delete_mongo_archived_batch")
def delete_mongo_archived_batch(
    collection: str,
    db: str,
    archive_end_ts: str,
    date_field: str = "updatedAt",
    batch_limit: int = 2000,
) -> Dict[str, Any]:
    """
    Deletes only documents that satisfy BOTH:
      1) date_field < archive_end_ts
      2) eligibility rules (pending>24h uses createdAt)

    eligibility cutoff is frozen at archive_end (stable per run).
    """
    archive_end = datetime.fromisoformat(archive_end_ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    archive_end_naive = archive_end.replace(tzinfo=None)

    eligibility = extra_query_for_collection(collection, now_utc=archive_end)

    base_filter: Dict[str, Any] = {date_field: {"$lt": archive_end_naive}}
    query: Dict[str, Any] = {"$and": [base_filter, eligibility]} if eligibility else base_filter

    client = _mongo_client()
    try:
        coll = client[db][collection]

        docs = list(coll.find(query, {"_id": 1}).sort("_id", 1).limit(int(batch_limit)))

        if not docs:
            return {"collection": collection, "deleted": 0, "done": True}

        ids = [d["_id"] for d in docs]

        activity.heartbeat({"collection": collection, "stage": "deleting", "count": len(ids)})

        res = coll.delete_many({"_id": {"$in": ids}})

        activity.heartbeat({"collection": collection, "stage": "deleted", "deleted": int(res.deleted_count)})

        return {"collection": collection, "deleted": int(res.deleted_count), "done": False}

    finally:
        client.close()
