"""
activities/predict_recharge_mongo_activities.py
=================================================
Activities for PredictRechargeMongoWorkflow.

  fetch_meter_features_mongo — reads the latest feature document from
                                MongoDB staging_bill_vending.model_features
                                (populated by the gcs_mongodb_dag Airflow
                                pipeline) instead of BigQuery model_ready_v2.

  predict_and_upsert         — unchanged, reused directly from
                                predict_recharge_activities. Inference and
                                the MongoDB upsert target
                                (recommendation_notify) don't depend on
                                where the feature row came from.
"""

import os
import logging
from datetime import date, datetime
from typing import Optional

import pandas as pd
from pymongo.collection import Collection
from temporalio import activity

from clients.mongo_client import MongoClientManager
from activities.predict_recharge_activities import MIN_RECHARGES, predict_and_upsert  # noqa: F401 (re-exported for worker.py)

logger = logging.getLogger(__name__)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


FEATURES_DB  = _env("MODEL_FEATURES_DB",  "staging_bill_vending")
FEATURES_COL = _env("MODEL_FEATURES_COL", "model_features")

_mongo_manager: MongoClientManager | None = None


def _get_features_collection() -> Collection:
    """
    Returns the MongoDB collection holding engineered model features.
    Uses the same MongoClientManager pattern as the rest of the codebase —
    MONGO_URI already points at the staging cluster that also hosts
    recommendation_notify.
    """
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env(uri_env="MONGO_URI")
    db = _mongo_manager.connect()[FEATURES_DB]
    logger.debug(
        "Using MongoDB collection for model features",
        extra={"database": FEATURES_DB, "collection": FEATURES_COL},
    )
    return db[FEATURES_COL]


# ── Activities ─────────────────────────────────────────────────────────────────

@activity.defn
async def fetch_meter_features_mongo(meter_number: str) -> Optional[dict]:
    """
    Fetches the most recent feature document for this meter from MongoDB
    staging_bill_vending.model_features. Returns None if the meter has
    fewer than MIN_RECHARGES or is not found.

    Mongo equivalent of the BigQuery QUALIFY ROW_NUMBER() dedup: sort by
    transaction_date descending and take the latest document, since a
    meter can have one feature row per extraction batch.
    """
    collection = _get_features_collection()
    doc = collection.find_one(
        {"meter_number": meter_number},
        sort=[("transaction_date", -1)],
    )

    if doc is None:
        logger.warning(
            "fetch_meter_features_mongo: meter %s not found in model_features",
            meter_number,
        )
        return None

    n_recharges = int(doc.get("n_recharges_total") or 0)
    if n_recharges < MIN_RECHARGES:
        logger.info(
            "fetch_meter_features_mongo: meter %s has only %d recharges — skipping",
            meter_number, n_recharges,
        )
        return None

    # Serialise to a plain dict for Temporal — same shape predict_and_upsert
    # already expects from the BigQuery path (feature keys + meter_number +
    # transaction_date + avg_recharge_interval_days + n_recharges_total +
    # util/state/area, all present in model_features).
    row = {k: v for k, v in doc.items() if k not in ("_id", "_source_file")}
    for k, v in row.items():
        if isinstance(v, datetime):
            row[k] = str(v)
        elif isinstance(v, date):
            row[k] = v.isoformat()
        elif not isinstance(v, str) and v is not None and pd.isna(v):
            row[k] = None
    return row
