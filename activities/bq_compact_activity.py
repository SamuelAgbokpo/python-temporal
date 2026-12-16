# activities/bq_compact_activity.py
from __future__ import annotations

import os
import re
from typing import List

from google.cloud import bigquery
from google.api_core.exceptions import NotFound
from temporalio import activity

logger = activity.logger

BQ_PROJECT = os.getenv("BQ_PROJECT")
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")
BQ_STAGING_DATASET = os.getenv("BQ_STAGING_DATASET", "accelerate_db")
BQ_STAGING_PREFIX = os.getenv("BQ_STAGING_PREFIX", "stg_")

def _client() -> bigquery.Client:
    return bigquery.Client(project=BQ_PROJECT) if BQ_PROJECT else bigquery.Client()

def sanitize_base_name(collection: str) -> str:
    name = (collection or "").lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    if not re.match(r"^[a-zA-Z_]", name):
        name = f"t_{name}"
    return name

def _table_exists(client: bigquery.Client, table_fq: str) -> bool:
    try:
        client.get_table(table_fq)
        return True
    except NotFound:
        return False

def _get_columns(client: bigquery.Client, table_fq: str) -> List[str]:
    tbl = client.get_table(table_fq)
    return [f.name for f in tbl.schema]

def _count_rows(client: bigquery.Client, table_fq: str) -> int:
    sql = f"SELECT COUNT(*) AS cnt FROM `{table_fq}`"
    job = client.query(sql, location=BQ_LOCATION)
    rows = list(job.result())
    return int(rows[0]["cnt"] or 0) if rows else 0

def _pick_order_field(cols: List[str]) -> str:
    # Prefer source freshness
    pref = [
        os.getenv("BQ_STAGE_ORDER_FIELD", "updatedAt"),
        "updatedAt",
        "createdAt",
        "etl_extracted_at",
        "_PARTITIONTIME",
    ]
    s = set(cols)
    for f in pref:
        if f in s:
            return f
    return "_id"

@activity.defn(name="compact_staging_collection_latest")
def compact_staging_collection_latest(collection: str) -> str:
    client = _client()
    project = client.project

    base = sanitize_base_name(collection)
    staging_table_fq = f"{project}.{BQ_STAGING_DATASET}.{BQ_STAGING_PREFIX}{base}"

    if not _table_exists(client, staging_table_fq):
        msg = f"COMPACT skipped: staging table missing: {staging_table_fq}"
        logger.warning(msg)
        return msg

    cols = _get_columns(client, staging_table_fq)
    if "_id" not in cols:
        raise RuntimeError(f"Cannot compact {staging_table_fq}: missing _id column")

    order_field = _pick_order_field(cols)
    before = _count_rows(client, staging_table_fq)

    sql = f"""
    CREATE OR REPLACE TABLE `{staging_table_fq}` AS
    SELECT * EXCEPT(row_num)
    FROM (
      SELECT
        *,
        ROW_NUMBER() OVER (
          PARTITION BY _id
          ORDER BY `{order_field}` DESC
        ) AS row_num
      FROM `{staging_table_fq}`
    )
    WHERE row_num = 1
    """

    logger.info("Compacting staging: table=%s order_field=%s before=%d", staging_table_fq, order_field, before)
    client.query(sql, location=BQ_LOCATION).result()

    after = _count_rows(client, staging_table_fq)
    msg = f"COMPACT completed table={staging_table_fq} order_field={order_field} rows_before={before} rows_after={after}"
    logger.info(msg)
    return msg
