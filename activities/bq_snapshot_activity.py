# activities/bq_snapshot_activity.py
from __future__ import annotations

import os
import re
from typing import List, Tuple, Optional

from google.cloud import bigquery
from google.api_core.exceptions import NotFound, GoogleAPIError
from temporalio import activity

BQ_PROJECT = os.getenv("BQ_PROJECT")
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")

BQ_STAGING_DATASET = os.getenv("BQ_STAGING_DATASET", "accelerate_db")
BQ_PROD_DATASET = os.getenv("BQ_PROD_DATASET", "mongo_prod")


def get_bq_client() -> bigquery.Client:
    return bigquery.Client(project=BQ_PROJECT) if BQ_PROJECT else bigquery.Client()


def sanitize_base_name(collection: str) -> str:
    name = (collection or "").lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    if not re.match(r"^[a-zA-Z_]", name):
        name = f"t_{name}"
    return name


def ensure_prod_dataset_exists(client: bigquery.Client) -> None:
    dataset_id = f"{client.project}.{BQ_PROD_DATASET}"
    try:
        client.get_dataset(dataset_id)
    except NotFound:
        dataset = bigquery.Dataset(dataset_id)
        dataset.location = BQ_LOCATION
        client.create_dataset(dataset)


def get_table_row_count(client: bigquery.Client, fully_qualified_table: str) -> int:
    sql = f"SELECT COUNT(*) AS cnt FROM `{fully_qualified_table}`"
    job = client.query(sql, location=BQ_LOCATION)
    rows = list(job.result())
    return int(rows[0]["cnt"]) if rows else 0


def get_staging_columns_with_types(client: bigquery.Client, base_name: str) -> List[Tuple[str, str]]:
    project_id = client.project
    sql = f"""
    SELECT column_name, data_type
    FROM `{project_id}.{BQ_STAGING_DATASET}.INFORMATION_SCHEMA.COLUMNS`
    WHERE table_name = 'stg_{base_name}'
    ORDER BY ordinal_position
    """
    job = client.query(sql, location=BQ_LOCATION)
    return [(row["column_name"], row["data_type"]) for row in job]


def _epoch_int_to_ts_sql(expr: str) -> str:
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


def _ts_expr(alias: str, col: str, dtype: str) -> str:
    raw = f"{alias}.`{col}`"
    t = (dtype or "").upper()
    if t == "INT64":
        return _epoch_int_to_ts_sql(raw)
    if t == "STRING":
        return f"SAFE.TIMESTAMP({raw})"
    return raw


def build_snapshot_projection_exprs(cols_with_types: List[Tuple[str, str]], alias: str) -> List[str]:
    """
    - drops etl_* and helper cols
    - createdAt/updatedAt: SAFE convert
    - updatedAt: COALESCE(updatedAt_ts, createdAt_ts) if both exist
    """
    dtype_map = {c: t for c, t in cols_with_types}

    exprs: List[str] = []

    created_expr: Optional[str] = None
    if "createdAt" in dtype_map:
        created_expr = _ts_expr(alias, "createdAt", dtype_map["createdAt"]) + " AS `createdAt`"

    if "updatedAt" in dtype_map:
        upd_raw = _ts_expr(alias, "updatedAt", dtype_map["updatedAt"])
        if "createdAt" in dtype_map:
            cr_raw = _ts_expr(alias, "createdAt", dtype_map["createdAt"])
            updated_expr = f"COALESCE({upd_raw}, {cr_raw}) AS `updatedAt`"
        else:
            updated_expr = f"{upd_raw} AS `updatedAt`"
    else:
        updated_expr = None

    for col, _dtype in cols_with_types:
        if col.startswith("etl_") or col in ("row_num", "_PARTITIONTIME"):
            continue

        if col == "createdAt":
            if created_expr:
                exprs.append(created_expr)
            continue

        if col == "updatedAt":
            if updated_expr:
                exprs.append(updated_expr)
            continue

        exprs.append(f"{alias}.`{col}`")

    return exprs


def build_merge_source_expr(col: str, dtype: str, alias: str = "S", created_dtype: Optional[str] = None) -> str:
    """
    Source expr for incremental MERGE.
    - createdAt: SAFE convert
    - updatedAt: SAFE convert + COALESCE(updatedAt, createdAt)
    """
    if col == "createdAt":
        return _ts_expr(alias, "createdAt", dtype)

    if col == "updatedAt":
        upd = _ts_expr(alias, "updatedAt", dtype)
        if created_dtype:
            cr = _ts_expr(alias, "createdAt", created_dtype)
            return f"COALESCE({upd}, {cr})"
        return upd

    return f"{alias}.`{col}`"


# -----------------------------
# list_staging_collections(prefix)
# -----------------------------
@activity.defn(name="list_staging_collections")
def list_staging_collections(prefix: str = "stg_") -> List[str]:
    """
    Returns base names of staging tables in BQ_STAGING_DATASET.
    e.g. tables: stg_users, stg_apilogs -> returns ["apilogs", "users"]
    """
    client = get_bq_client()
    project = client.project
    prefix = prefix or "stg_"

    sql = f"""
    SELECT table_name
    FROM `{project}.{BQ_STAGING_DATASET}.INFORMATION_SCHEMA.TABLES`
    WHERE table_name LIKE @like_pat
    """
    from google.cloud import bigquery  # type: ignore

    job = client.query(
        sql,
        location=BQ_LOCATION,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("like_pat", "STRING", f"{prefix}%")
            ]
        ),
    )

    base_names: List[str] = []
    for row in job:
        t = row["table_name"]
        if isinstance(t, str) and t.startswith(prefix):
            base_names.append(t[len(prefix):])

    return sorted(set(base_names))


@activity.defn(name="snapshot_collection_from_staging")
def snapshot_collection_from_staging(collection_name: str) -> str:
    client = get_bq_client()
    project = client.project

    base_name = sanitize_base_name(collection_name)
    staging_table_fqn = f"{project}.{BQ_STAGING_DATASET}.stg_{base_name}"
    prod_table_fqn = f"{project}.{BQ_PROD_DATASET}.{base_name}"

    try:
        client.get_table(staging_table_fqn)
    except NotFound:
        msg = f"snapshot_collection_from_staging: staging not found: {staging_table_fqn}"
        activity.logger.error(msg)
        return msg

    ensure_prod_dataset_exists(client)

    try:
        before_count = get_table_row_count(client, prod_table_fqn)
    except NotFound:
        before_count = 0
    except GoogleAPIError:
        before_count = -1

    cols_with_types = get_staging_columns_with_types(client, base_name)
    if not cols_with_types:
        msg = f"snapshot_collection_from_staging: no columns found in {staging_table_fqn}"
        activity.logger.error(msg)
        return msg

    projection_exprs = build_snapshot_projection_exprs(cols_with_types, alias="ordered")
    if not projection_exprs:
        msg = f"snapshot_collection_from_staging: no non-ETL cols for {staging_table_fqn}"
        activity.logger.error(msg)
        return msg

    projection_sql = ",\n      ".join(projection_exprs)

    snapshot_sql = f"""
    CREATE OR REPLACE TABLE `{prod_table_fqn}` AS
    WITH ordered AS (
      SELECT
        *,
        ROW_NUMBER() OVER (
          PARTITION BY _id
          ORDER BY etl_extracted_at DESC
        ) AS row_num
      FROM `{staging_table_fqn}`
    )
    SELECT
      {projection_sql}
    FROM ordered
    WHERE row_num = 1
    """

    job = client.query(snapshot_sql, location=BQ_LOCATION)
    job.result()

    try:
        after_count = get_table_row_count(client, prod_table_fqn)
    except GoogleAPIError:
        after_count = -1

    return (
        f"Snapshot completed for collection={collection_name}. "
        f"staging_table={staging_table_fqn}, prod_table={prod_table_fqn}, "
        f"rows_before={before_count}, rows_after={after_count}"
    )


@activity.defn(name="incremental_merge_collection_from_staging")
def incremental_merge_collection_from_staging(collection_name: str) -> str:
    client = get_bq_client()
    project = client.project

    base_name = sanitize_base_name(collection_name)
    staging_table_fqn = f"{project}.{BQ_STAGING_DATASET}.stg_{base_name}"
    prod_table_fqn = f"{project}.{BQ_PROD_DATASET}.{base_name}"

    try:
        client.get_table(staging_table_fqn)
    except NotFound:
        msg = f"incremental_merge_collection_from_staging: staging not found: {staging_table_fqn}"
        activity.logger.error(msg)
        return msg

    ensure_prod_dataset_exists(client)

    try:
        client.get_table(prod_table_fqn)
        prod_exists = True
    except NotFound:
        prod_exists = False

    if not prod_exists:
        return snapshot_collection_from_staging(collection_name)

    cols_with_types = get_staging_columns_with_types(client, base_name)
    dtype_map = {c: t for c, t in cols_with_types}

    if "_id" not in dtype_map:
        return f"incremental_merge_collection_from_staging: no _id in {staging_table_fqn}"

    created_dtype = dtype_map.get("createdAt")

    data_cols = [
        (c, t)
        for c, t in cols_with_types
        if c != "_id" and not c.startswith("etl_") and c != "_PARTITIONTIME"
    ]
    if not data_cols:
        return f"incremental_merge_collection_from_staging: no data cols in {staging_table_fqn}"

    set_fragments: List[str] = []
    insert_cols: List[str] = ["_id"]
    insert_vals: List[str] = ["S.`_id`"]

    for col, dtype in data_cols:
        src_expr = build_merge_source_expr(col, dtype, alias="S", created_dtype=created_dtype)
        set_fragments.append(f"T.`{col}` = {src_expr}")
        insert_cols.append(col)
        insert_vals.append(src_expr)

    # IMPORTANT: precompute strings containing "\n" outside f-string expressions
    set_clause = ",\n          ".join(set_fragments)
    insert_cols_sql = ", ".join([f"`{c}`" for c in insert_cols])
    insert_vals_sql = ", ".join(insert_vals)

    merge_sql = f"""
    MERGE `{prod_table_fqn}` AS T
    USING (
      SELECT * EXCEPT(row_num)
      FROM (
        SELECT
          *,
          ROW_NUMBER() OVER (
            PARTITION BY _id
            ORDER BY etl_extracted_at DESC
          ) AS row_num
        FROM `{staging_table_fqn}`
      )
      WHERE row_num = 1
    ) AS S
    ON T._id = S._id

    WHEN MATCHED THEN
      UPDATE SET
          {set_clause}

    WHEN NOT MATCHED THEN
      INSERT ({insert_cols_sql})
      VALUES ({insert_vals_sql})
    """

    before_count = get_table_row_count(client, prod_table_fqn)
    job = client.query(merge_sql, location=BQ_LOCATION)
    job.result()
    after_count = get_table_row_count(client, prod_table_fqn)

    return (
        f"Incremental MERGE completed for collection={collection_name}. "
        f"staging_table={staging_table_fqn}, prod_table={prod_table_fqn}, "
        f"rows_before={before_count}, rows_after={after_count}"
    )
