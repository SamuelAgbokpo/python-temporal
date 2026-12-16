# activities/mongo_export_activity.py
import logging
import os
from datetime import datetime, timezone, date
from typing import List, Optional, Dict, Any
from pathlib import Path
from io import BytesIO

from pymongo import MongoClient
import pandas as pd
from google.cloud import storage
from temporalio import activity

from common.cutoff import parse_iso_z  # safe to import (dependency-free module)

logger = logging.getLogger("etl_mongo.activities")
logger.setLevel(logging.INFO)


def _validate_required(cfg: Dict[str, Any]) -> None:
    required = ["mongo_uri", "db", "gcs_bucket", "gcp_cred_path"]
    missing = [k for k in required if not cfg.get(k)]
    if missing:
        raise ValueError(f"Missing required config keys: {', '.join(missing)}")


def _normalize_numeric_float(series: pd.Series) -> pd.Series:
    return pd.to_numeric(
        series.replace({"N/A": None, "n/a": None, "NA": None, "": None}),
        errors="coerce",
    ).astype("float64")


def _epoch_to_datetime(v: int) -> Optional[datetime]:
    """
    Heuristic epoch int -> datetime (UTC-naive for Mongo query compatibility).
    Supports seconds/millis/micros/nanos.
    """
    try:
        if v < 0:
            return None
        # nanos
        if v >= 100000000000000000:
            dt = datetime.fromtimestamp(v / 1_000_000_000, tz=timezone.utc)
        # micros
        elif v >= 100000000000000:
            dt = datetime.fromtimestamp(v / 1_000_000, tz=timezone.utc)
        # millis
        elif v >= 100000000000:
            dt = datetime.fromtimestamp(v / 1000, tz=timezone.utc)
        # seconds
        else:
            dt = datetime.fromtimestamp(v, tz=timezone.utc)

        # store naive UTC for Mongo queries
        return dt.replace(tzinfo=None)
    except Exception:
        return None


def _normalize_datetime_value(v: Any) -> Any:
    """
    Normalize a single field value into something pandas can convert reliably:
      - datetime -> keep (naive)
      - int epoch -> datetime (naive)
      - string -> keep (let pandas parse)
      - else -> keep as-is
    """
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, int):
        dt = _epoch_to_datetime(v)
        return dt if dt is not None else v
    return v


def _to_naive_utc(dt_aware_utc: datetime) -> datetime:
    """
    Convert tz-aware UTC datetime -> naive UTC datetime (Mongo query style).
    """
    dt_utc = dt_aware_utc.astimezone(timezone.utc)
    return dt_utc.replace(tzinfo=None)


@activity.defn(name="build_mongo_config")
def build_mongo_config() -> Dict[str, Any]:
    cfg = {
        "mongo_uri": os.getenv("MONGO_URI"),
        "db": os.getenv("MONGO_DB"),
        "gcs_bucket": os.getenv("GCS_BUCKET"),
        "gcp_cred_path": os.getenv("GOOGLE_APPLICATION_CREDENTIALS"),
        "date_field": os.getenv("DATE_FIELD", "updatedAt"),
        "collection_include": os.getenv("COLLECTION_INCLUDE", ""),
        "collection_exclude": os.getenv("COLLECTION_EXCLUDE", ""),
        "max_months": os.getenv("MAX_MONTHS"),
    }

    _validate_required(cfg)

    cred_path = Path(cfg["gcp_cred_path"])
    if not cred_path.is_absolute():
        root = Path(__file__).resolve().parents[1]
        cred_path = (root / cred_path).resolve()

    if not cred_path.exists():
        raise FileNotFoundError(f"GCP credential file not found at resolved path: {cred_path}")

    cfg["gcp_cred_path"] = str(cred_path)
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = cfg["gcp_cred_path"]

    logger.info(
        "build_mongo_config: configuration built and validated "
        f"(db={cfg['db']}, bucket={cfg['gcs_bucket']}, date_field={cfg['date_field']})"
    )
    return cfg


@activity.defn(name="list_mongo_collections")
def list_mongo_collections(config: Dict[str, Any]) -> List[str]:
    _validate_required(config)
    client = MongoClient(config["mongo_uri"])
    try:
        db = client[config["db"]]
        collections = db.list_collection_names()
        logger.info("Discovered %d collections in db '%s'", len(collections), config["db"])
        return collections
    finally:
        client.close()


@activity.defn(name="get_earliest_doc_date")
def get_earliest_doc_date(config: Dict[str, Any]) -> Optional[str]:
    _validate_required(config)
    if not config.get("collection"):
        raise ValueError("Config must include 'collection' for get_earliest_doc_date")

    date_field = config.get("date_field", "updatedAt")
    client = MongoClient(config["mongo_uri"])
    try:
        coll = client[config["db"]][config["collection"]]
        cursor = coll.find({date_field: {"$exists": True}}).sort(date_field, 1).limit(1)

        for d in cursor:
            val = d.get(date_field)
            if isinstance(val, datetime):
                iso = val.replace(tzinfo=None).isoformat()
                logger.info("Earliest %s for collection %s: %s", date_field, config["collection"], iso)
                return iso

        logger.info("No datetime %s found for collection %s", date_field, config["collection"])
        return None
    finally:
        client.close()


@activity.defn(name="export_mongo_month_to_gcs")
def export_mongo_month_to_gcs(year: int, month: int, config: Dict[str, Any]) -> str:
    """
    Existing monthly exporter (kept).
    """
    _validate_required(config)
    if not config.get("collection"):
        raise ValueError("Config must include 'collection' for export_mongo_month_to_gcs")

    collection_name = config["collection"]
    date_field = config.get("date_field", "updatedAt")
    etl_run_id = config.get("etl_run_id", "unknown_run")

    client = MongoClient(config["mongo_uri"])
    try:
        coll = client[config["db"]][collection_name]

        start = datetime(year, month, 1)
        end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
        query = {date_field: {"$gte": start, "$lt": end}}

        logger.info("%s: querying %s in range [%s, %s)", collection_name, date_field, start, end)

        count = coll.count_documents(query)
        logger.info("%s: count_documents=%d", collection_name, count)

        if count == 0:
            msg = f"{collection_name}: No docs found for {year}-{month:02d}"
            logger.info(msg)
            return msg

        docs: List[Dict[str, Any]] = []
        for doc in coll.find(query):
            doc["_id"] = str(doc["_id"])

            # Normalize known time fields
            for tf in {date_field, "createdAt", "updatedAt"}:
                if tf in doc:
                    doc[tf] = _normalize_datetime_value(doc.get(tf))

            docs.append(doc)

        df = pd.DataFrame(docs)

        if "__v" not in df.columns:
            df["__v"] = None

        for tf in [date_field, "createdAt", "updatedAt"]:
            if tf in df.columns:
                df[tf] = pd.to_datetime(df[tf], errors="coerce")

        if "_id" in df.columns:
            df["_id"] = df["_id"].astype(str)

        numeric_fields = [
            "amount",
            "actual_amount",
            "amount_charged",
            "amount_dispense",
            "commission_amount",
            "remaining_bal",
            "balance",
            "total_payment",
        ]
        for col in numeric_fields:
            if col in df.columns:
                df[col] = _normalize_numeric_float(df[col])

        df["__v"] = _normalize_numeric_float(df["__v"])

        etl_extracted_at = datetime.now(timezone.utc)
        df["etl_collection"] = collection_name
        df["etl_extracted_at"] = etl_extracted_at
        df["etl_year"] = year
        df["etl_month"] = month
        df["etl_run_id"] = etl_run_id
        df["etl_partition_date"] = date(year, month, 1)

        protected = {date_field, "createdAt", "updatedAt"}
        obj_cols = [c for c in df.select_dtypes(include=["object"]).columns if c not in protected]
        for col in obj_cols:
            df[col] = df[col].astype(str)

        buffer = BytesIO()
        try:
            df.to_parquet(buffer, engine="pyarrow", compression="snappy", index=False)
        except ImportError:
            df.to_parquet(
                buffer,
                engine="fastparquet",
                compression="snappy",
                index=False,
                object_encoding="utf8",
            )
        buffer.seek(0)

        storage_client = storage.Client()
        bucket = storage_client.bucket(config["gcs_bucket"])
        blob_name = f"mongo_raw/{collection_name}/year={year}/month={month:02d}/data.parquet"
        blob = bucket.blob(blob_name)
        blob.upload_from_file(buffer, rewind=True)

        gcs_uri = f"gs://{config['gcs_bucket']}/{blob_name}"
        logger.info("%s: Export successful → %s", collection_name, gcs_uri)
        return gcs_uri

    finally:
        client.close()


@activity.defn(name="export_mongo_window_to_gcs")
def export_mongo_window_to_gcs(start_ts: str, end_ts: str, config: Dict[str, Any]) -> str:
    """
    NEW: Export documents for an arbitrary UTC window [start_ts, end_ts) into GCS as Parquet.

    - start_ts/end_ts: ISO strings, may include trailing 'Z'
    - Mongo query uses naive UTC datetimes
    - Output path includes date/hour to avoid overwriting:
        mongo_raw/<collection>/window_date=YYYY-MM-DD/window_hour=HH/data.parquet
      (HH derived from start_ts in UTC)
    """
    _validate_required(config)
    if not config.get("collection"):
        raise ValueError("Config must include 'collection' for export_mongo_window_to_gcs")

    collection_name = config["collection"]
    date_field = config.get("date_field", "updatedAt")
    etl_run_id = config.get("etl_run_id", "unknown_run")

    # Parse ISO into tz-aware UTC, then convert to naive UTC for Mongo query
    start_aware = parse_iso_z(start_ts)
    end_aware = parse_iso_z(end_ts)
    start = _to_naive_utc(start_aware)
    end = _to_naive_utc(end_aware)

    if not (start < end):
        raise ValueError(f"Invalid window: start_ts must be < end_ts (start={start_ts}, end={end_ts})")

    client = MongoClient(config["mongo_uri"])
    try:
        coll = client[config["db"]][collection_name]
        query = {date_field: {"$gte": start, "$lt": end}}

        logger.info(
            "%s: window export date_field=%s range=[%s, %s)",
            collection_name,
            date_field,
            start,
            end,
        )

        count = coll.count_documents(query)
        logger.info("%s: count_documents=%d", collection_name, count)
        if count == 0:
            msg = f"{collection_name}: No docs in window [{start_ts}, {end_ts})"
            logger.info(msg)
            return msg

        docs: List[Dict[str, Any]] = []
        for doc in coll.find(query):
            doc["_id"] = str(doc["_id"])
            for tf in {date_field, "createdAt", "updatedAt"}:
                if tf in doc:
                    doc[tf] = _normalize_datetime_value(doc.get(tf))
            docs.append(doc)

        df = pd.DataFrame(docs)

        if "__v" not in df.columns:
            df["__v"] = None

        for tf in [date_field, "createdAt", "updatedAt"]:
            if tf in df.columns:
                df[tf] = pd.to_datetime(df[tf], errors="coerce")

        if "_id" in df.columns:
            df["_id"] = df["_id"].astype(str)

        numeric_fields = [
            "amount",
            "actual_amount",
            "amount_charged",
            "amount_dispense",
            "commission_amount",
            "remaining_bal",
            "balance",
            "total_payment",
        ]
        for col in numeric_fields:
            if col in df.columns:
                df[col] = _normalize_numeric_float(df[col])

        df["__v"] = _normalize_numeric_float(df["__v"])

        # ETL metadata
        etl_extracted_at = datetime.now(timezone.utc)
        df["etl_collection"] = collection_name
        df["etl_extracted_at"] = etl_extracted_at
        df["etl_run_id"] = etl_run_id

        # Keep window metadata
        df["etl_window_start"] = start_aware
        df["etl_window_end"] = end_aware

        # Derive partition helpers
        window_date = start_aware.date()   # UTC date
        window_hour = start_aware.hour     # UTC hour

        df["etl_window_date"] = window_date
        df["etl_window_hour"] = window_hour

        # IMPORTANT: don't stringify timestamp fields
        protected = {date_field, "createdAt", "updatedAt"}
        obj_cols = [c for c in df.select_dtypes(include=["object"]).columns if c not in protected]
        for col in obj_cols:
            df[col] = df[col].astype(str)

        buffer = BytesIO()
        try:
            df.to_parquet(buffer, engine="pyarrow", compression="snappy", index=False)
        except ImportError:
            df.to_parquet(
                buffer,
                engine="fastparquet",
                compression="snappy",
                index=False,
                object_encoding="utf8",
            )
        buffer.seek(0)

        storage_client = storage.Client()
        bucket = storage_client.bucket(config["gcs_bucket"])

        # Use date/hour to keep deterministic file naming and avoid overwrites
        blob_name = (
            f"mongo_raw/{collection_name}/"
            f"window_date={window_date.isoformat()}/"
            f"window_hour={window_hour:02d}/"
            f"data.parquet"
        )
        blob = bucket.blob(blob_name)
        blob.upload_from_file(buffer, rewind=True)

        gcs_uri = f"gs://{config['gcs_bucket']}/{blob_name}"
        logger.info("%s: Window export successful → %s", collection_name, gcs_uri)
        return gcs_uri

    finally:
        client.close()


@activity.defn(name="get_mongo_collection_count")
def get_mongo_collection_count(
    collection: str,
    cutoff_iso: str | None = None,
    date_field: str = "updatedAt",
) -> int:
    mongo_uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB")
    if not mongo_uri or not db_name:
        raise ValueError("get_mongo_collection_count: MONGO_URI or MONGO_DB not set.")

    client = MongoClient(mongo_uri)
    try:
        coll = client[db_name][collection]
        query: Dict[str, Any] = {}
        if cutoff_iso:
            cutoff_dt = datetime.fromisoformat(cutoff_iso)
            query = {date_field: {"$lt": cutoff_dt}}
        return int(coll.count_documents(query))
    finally:
        client.close()
