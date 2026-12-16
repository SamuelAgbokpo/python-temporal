# activities/bq_load_activity.py
import os
import re
from typing import Tuple, Optional, List

from google.cloud import bigquery, storage
from google.api_core.exceptions import NotFound, GoogleAPIError
from temporalio import activity

GCS_BUCKET = os.getenv("GCS_BUCKET", "femi-data-bucket")
GCS_PREFIX = os.getenv("GCS_MONGO_PREFIX", "mongo_raw/")

BQ_PROJECT = os.getenv("BQ_PROJECT")
BQ_DATASET = os.getenv("BQ_DATASET", "accelerate_db")
BQ_LOCATION = os.getenv("BQ_LOCATION", "US")

PARTITION_FIELD = os.getenv("BQ_PARTITION_FIELD", "etl_partition_date")


def sanitize_table_name(collection: str) -> str:
    name = collection.lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    if not re.match(r"^[a-zA-Z_]", name):
        name = f"t_{name}"
    return f"stg_{name}"


def parse_gcs_path(blob_name: str) -> Optional[Tuple[str, str]]:
    """
    Supports BOTH formats:

    (A) Monthly:
      mongo_raw/<collection>/year=YYYY/month=MM/data.parquet

    (B) Daily rolling window:
      mongo_raw/<collection>/window_date=YYYY-MM-DD/window_hour=HH/data.parquet

    Returns: (collection, mode) where mode is "monthly" or "window".
    We don't strictly need year/month/day for loading; it always appends into staging.
    """
    monthly = r"^mongo_raw/([^/]+)/year=\d{4}/month=\d{2}/data\.parquet$"
    window = r"^mongo_raw/([^/]+)/window_date=\d{4}-\d{2}-\d{2}/window_hour=\d{2}/data\.parquet$"

    m = re.match(monthly, blob_name)
    if m:
        return m.group(1), "monthly"
    m = re.match(window, blob_name)
    if m:
        return m.group(1), "window"
    return None


def get_bq_client() -> bigquery.Client:
    if BQ_PROJECT:
        return bigquery.Client(project=BQ_PROJECT)
    return bigquery.Client()


def ensure_dataset_exists() -> None:
    client = get_bq_client()
    dataset_id = f"{client.project}.{BQ_DATASET}"

    try:
        client.get_dataset(dataset_id)
        activity.logger.info("BigQuery dataset %s already exists", dataset_id)
    except NotFound:
        activity.logger.info(
            "BigQuery dataset %s not found, creating it in location %s",
            dataset_id,
            BQ_LOCATION,
        )
        dataset = bigquery.Dataset(dataset_id)
        dataset.location = BQ_LOCATION
        client.create_dataset(dataset)
        activity.logger.info("Created BigQuery dataset %s", dataset_id)


def load_parquet_blob_to_bq(blob_name: str, collection: str) -> int:
    gcs_uri = f"gs://{GCS_BUCKET}/{blob_name}"
    table_name = sanitize_table_name(collection)

    client = get_bq_client()
    dataset_id = f"{client.project}.{BQ_DATASET}"
    table_id = f"{dataset_id}.{table_name}"

    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        create_disposition=bigquery.CreateDisposition.CREATE_IF_NEEDED,
        time_partitioning=bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.DAY
        ),
        schema_update_options=[
            bigquery.SchemaUpdateOption.ALLOW_FIELD_ADDITION,
            bigquery.SchemaUpdateOption.ALLOW_FIELD_RELAXATION,
        ],
    )

    activity.logger.info("[LOAD] collection=%s → table=%s from %s", collection, table_id, gcs_uri)

    load_job = client.load_table_from_uri(gcs_uri, table_id, job_config=job_config)

    try:
        result = load_job.result()
    except GoogleAPIError:
        activity.logger.error("[BQ JOB ERROR] table=%s uri=%s errors=%s", table_id, gcs_uri, load_job.errors)
        raise

    dest_table = client.get_table(table_id)
    activity.logger.info(
        "[DONE] Loaded %d rows into %s. Table now has %d rows.",
        result.output_rows,
        table_id,
        dest_table.num_rows,
    )
    return result.output_rows


@activity.defn(name="load_all_parquet_to_bq_staging")
def load_all_parquet_to_bq_staging(max_files: Optional[int] = None) -> str:
    ensure_dataset_exists()

    storage_client = storage.Client()
    bucket = storage_client.bucket(GCS_BUCKET)

    blobs = bucket.list_blobs(prefix=GCS_PREFIX)

    total_files = 0
    processed_files = 0
    loaded_files = 0
    skipped_files = 0
    failed_files = 0
    total_rows = 0
    error_messages: List[str] = []

    activity.logger.info(
        "Starting BigQuery staging load from bucket=%s prefix=%s (max_files=%s)",
        GCS_BUCKET,
        GCS_PREFIX,
        str(max_files),
    )

    for blob in blobs:
        if not blob.name.endswith("data.parquet"):
            continue

        total_files += 1

        parsed = parse_gcs_path(blob.name)
        if not parsed:
            skipped_files += 1
            activity.logger.warning("[SKIP] Unexpected blob path: %s", blob.name)
            continue

        if max_files is not None and processed_files >= max_files:
            activity.logger.info("Reached max_files=%d, stopping early after %d processed", max_files, processed_files)
            break

        collection, mode = parsed

        try:
            rows_loaded = load_parquet_blob_to_bq(blob.name, collection)
            processed_files += 1
            loaded_files += 1
            total_rows += rows_loaded
            activity.logger.info("[OK] mode=%s blob=%s", mode, blob.name)
        except Exception as e:
            processed_files += 1
            failed_files += 1
            msg = f"Failed to load {blob.name} (collection={collection}, mode={mode}): {e}"
            error_messages.append(msg)
            activity.logger.error("[ERROR] %s", msg)

    summary = (
        f"GCS→BQ staging load completed. "
        f"files_seen={total_files}, loaded_files={loaded_files}, "
        f"skipped_files={skipped_files}, failed_files={failed_files}, "
        f"total_rows_loaded={total_rows}"
    )
    if max_files is not None:
        summary += f", max_files={max_files}"
    if error_messages:
        summary += f". Errors(sample)={' | '.join(error_messages[:5])}"

    activity.logger.info(summary)
    return summary
