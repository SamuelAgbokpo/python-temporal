# activities/bq_merge_activity.py..
from __future__ import annotations

import os
import re
import logging
from typing import List, Dict, Optional

from google.cloud import bigquery
from google.api_core.exceptions import NotFound, BadRequest
from temporalio import activity

logger = logging.getLogger("bq_merge")
logger.setLevel(logging.INFO)

BQ_PROJECT = os.getenv("BQ_PROJECT")  # optional
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")

BQ_STAGING_DATASET = os.getenv("BQ_STAGING_DATASET", "accelerate_db")
BQ_PROD_DATASET = os.getenv("BQ_PROD_DATASET", "mongo_prod")


def _client() -> bigquery.Client:
    return bigquery.Client(project=BQ_PROJECT) if BQ_PROJECT else bigquery.Client()


def _ensure_dataset(client: bigquery.Client, dataset: str) -> None:
    ds_id = f"{client.project}.{dataset}"
    try:
        client.get_dataset(ds_id)
    except NotFound:
        d = bigquery.Dataset(ds_id)
        d.location = BQ_LOCATION
        client.create_dataset(d)
        logger.info("Created dataset: %s", ds_id)


def _table_exists(client: bigquery.Client, table_fq: str) -> bool:
    try:
        client.get_table(table_fq)
        return True
    except NotFound:
        return False


def _count_rows(client: bigquery.Client, table_fq: str) -> int:
    sql = f"SELECT COUNT(*) AS cnt FROM `{table_fq}`"
    job = client.query(sql, location=BQ_LOCATION)
    rows = list(job.result())
    return int(rows[0].cnt or 0) if rows else 0


def _safe_ident(name: str) -> str:
    if not re.match(r"^[A-Za-z0-9_]+$", name):
        raise ValueError(f"Unsafe identifier: {name}")
    return name


def _pick_order_field(columns: List[str]) -> str:
    if "updatedAt" in columns:
        return "updatedAt"
    if "etl_extracted_at" in columns:
        return "etl_extracted_at"
    return "_PARTITIONTIME"


def _schema_map(tbl: bigquery.Table) -> Dict[str, str]:
    return {f.name: (f.field_type or "").upper() for f in tbl.schema}


def _is_int_type(t: str) -> bool:
    return (t or "").upper() in ("INT64", "INTEGER")


def _is_string_type(t: str) -> bool:
    return (t or "").upper() in ("STRING",)


def _epoch_int_to_timestamp_sql(expr: str) -> str:
    # SAFE.* prevents a single bad value from killing the whole MERGE
    return f"""
    (
      CASE
        WHEN {expr} IS NULL THEN NULL
        WHEN {expr} < 0 THEN NULL
        WHEN {expr} >= 100000000000000000 THEN SAFE.TIMESTAMP_MICROS(DIV({expr}, 1000))  -- nanos -> micros
        WHEN {expr} >= 100000000000000 THEN SAFE.TIMESTAMP_MICROS({expr})               -- micros
        WHEN {expr} >= 100000000000 THEN SAFE.TIMESTAMP_MILLIS({expr})                 -- millis
        ELSE SAFE.TIMESTAMP_SECONDS({expr})                                            -- seconds
      END
    )
    """.strip()


def _ts_expr(col: str, stg_type: str, alias: str = "src") -> str:
    raw = f"{alias}.`{col}`"
    if _is_int_type(stg_type):
        return _epoch_int_to_timestamp_sql(raw)
    if _is_string_type(stg_type):
        return f"SAFE.TIMESTAMP({raw})"
    return raw


def _src_expr(
    col: str,
    stg_types: Dict[str, str],
    alias: str = "src",
) -> str:
    """
    Column expression from staging:
      - createdAt/updatedAt: SAFE convert
      - updatedAt: COALESCE(updatedAt_expr, createdAt_expr) if both exist
    """
    if col in ("createdAt", "updatedAt"):
        stg_t = stg_types.get(col, "")
        expr = _ts_expr(col, stg_t, alias=alias)

        if col == "updatedAt" and "createdAt" in stg_types:
            created_expr = _ts_expr("createdAt", stg_types.get("createdAt", ""), alias=alias)
            return f"COALESCE({expr}, {created_expr})"

        return expr

    return f"{alias}.`{col}`"


def _allowed_prod_cols(prod_cols: List[str]) -> List[str]:
    out: List[str] = []
    for c in prod_cols:
        if c.startswith("etl_"):
            continue
        if c == "_PARTITIONTIME":
            continue
        out.append(c)
    return out


@activity.defn(name="merge_collection_from_staging")
def merge_collection_from_staging(collection: str) -> str:
    client = _client()
    project = client.project

    collection = _safe_ident(collection)

    staging_table_fq = f"{project}.{BQ_STAGING_DATASET}.stg_{collection}"
    prod_table_fq = f"{project}.{BQ_PROD_DATASET}.{collection}"

    _ensure_dataset(client, BQ_PROD_DATASET)

    if not _table_exists(client, staging_table_fq):
        raise RuntimeError(f"Staging table not found: {staging_table_fq}")

    # create prod if missing (drop etl_* columns)
    if not _table_exists(client, prod_table_fq):
        create_sql = f"""
        CREATE TABLE `{prod_table_fq}` AS
        SELECT * EXCEPT(
          etl_collection, etl_extracted_at, etl_year, etl_month, etl_run_id, etl_partition_date
        )
        FROM `{staging_table_fq}`
        WHERE 1=0
        """
        logger.info("Creating prod table from staging schema: %s", prod_table_fq)
        client.query(create_sql, location=BQ_LOCATION).result()

    stg_tbl = client.get_table(staging_table_fq)
    prod_tbl = client.get_table(prod_table_fq)

    stg_types = _schema_map(stg_tbl)
    prod_types = _schema_map(prod_tbl)

    if "_id" not in stg_types:
        raise RuntimeError(f"Staging table {staging_table_fq} has no _id; cannot MERGE")
    if "_id" not in prod_types:
        raise RuntimeError(f"Prod table {prod_table_fq} has no _id; cannot MERGE")

    prod_cols_all = list(prod_types.keys())
    prod_cols = _allowed_prod_cols(prod_cols_all)
    merge_cols = [c for c in prod_cols if c in stg_types]
    if "_id" not in merge_cols:
        merge_cols = ["_id"] + merge_cols

    order_field = _pick_order_field(list(stg_types.keys()))
    source_sql = f"""
    SELECT * EXCEPT(rn)
    FROM (
      SELECT
        *,
        ROW_NUMBER() OVER (
          PARTITION BY _id
          ORDER BY `{order_field}` DESC
        ) AS rn
      FROM `{staging_table_fq}`
    )
    WHERE rn = 1
    """

    set_parts: List[str] = []
    insert_cols: List[str] = []
    insert_vals: List[str] = []

    for col in merge_cols:
        insert_cols.append(f"`{col}`")
        expr = _src_expr(col, stg_types, alias="src")
        insert_vals.append(expr)

        if col == "_id":
            continue
        set_parts.append(f"prod.`{col}` = {expr}")

    if not set_parts:
        return f"MERGE skipped for collection={collection}: no updatable columns."

    merge_sql = f"""
    MERGE `{prod_table_fq}` AS prod
    USING ({source_sql}) AS src
    ON prod._id = src._id
    WHEN MATCHED THEN
      UPDATE SET
        {", ".join(set_parts)}
    WHEN NOT MATCHED THEN
      INSERT ({", ".join(insert_cols)})
      VALUES ({", ".join(insert_vals)})
    """

    before = _count_rows(client, prod_table_fq)

    try:
        client.query(merge_sql, location=BQ_LOCATION).result()
    except BadRequest as e:
        raise RuntimeError(f"BigQuery MERGE failed for collection={collection}. {e.message}") from e

    after = _count_rows(client, prod_table_fq)

    summary = (
        f"MERGE completed for collection={collection}. "
        f"staging_table={staging_table_fq}, prod_table={prod_table_fq}, "
        f"order_field={order_field}, rows_before={before}, rows_after={after}, "
        f"columns_merged={len(merge_cols)}"
    )
    logger.info(summary)
    return summary
