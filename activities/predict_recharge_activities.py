"""
activities/predict_recharge_activities.py
==========================================
Activities for PredictRechargeWorkflow.

  fetch_meter_features  — reads latest feature row from BigQuery model_ready_v2
                          (BigQuery unchanged — this is where the ML features live)

  predict_and_upsert    — runs LightGBM inference and writes the prediction
                          to MongoDB staging_bill_vending.recommendation_notify
                          One document per meter_number (upsert=True).
                          Grades the PREVIOUS prediction before overwriting it
                          so every transaction becomes a labelled training record.
"""

import io
import os
import logging
from datetime import date, datetime, timezone
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from google.cloud import bigquery, storage
from pymongo.collection import Collection
from temporalio import activity

from clients.mongo_client import MongoClientManager

logger = logging.getLogger(__name__)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


PROJECT_ID    = _env("GCP_PROJECT",                "engineering-data-467714")
DATASET_ID    = _env("BQ_DATASET",                 "features")
MODEL_PATH    = _env("MODEL_PATH",                 "gs://femi-data-bucket/models/lightgbm_dow_model.pkl")
MIN_RECHARGES = int(_env("MIN_RECHARGES",          "5"))
NOTIFY_DB     = _env("RECHARGE_NOTIFICATION_DB",   "staging_bill_vending")
NOTIFY_COL    = _env("RECHARGE_NOTIFICATION_COL",  "recommendation_notify")

DOW_ORDER  = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
INT_TO_DOW = {i: d for i, d in enumerate(DOW_ORDER)}
DOW_TO_INT = {d: i for d, i in INT_TO_DOW.items()}


def _load_model(model_path: str):
    """
    Loads the LightGBM model. Supports gs:// URIs (downloaded into memory via
    the GCS client) as well as plain local filesystem paths, so the model
    artifact no longer has to be committed to the repo.
    """
    if model_path.startswith("gs://"):
        bucket_name, blob_name = model_path[len("gs://"):].split("/", 1)
        blob = storage.Client().bucket(bucket_name).blob(blob_name)
        return joblib.load(io.BytesIO(blob.download_as_bytes()))
    return joblib.load(model_path)


# ── Module-level singletons (loaded once when worker starts) ───────────────────
logger.info("Loading model from %s ...", MODEL_PATH)
_model       = _load_model(MODEL_PATH)
_bq          = bigquery.Client(project=PROJECT_ID)
_mongo_manager: MongoClientManager | None = None

FEATURE_COLS = _model.feature_name()
CAT_COLS     = [
    "day_of_week", "state", "area", "util", "platform", "tariff_band",
    "state_density_category", "area_population_category",
]


def _get_notification_collection() -> Collection:
    """
    Returns the MongoDB collection for recharge notifications.
    Uses the same MongoClientManager pattern as the rest of the codebase.
    Accesses staging_bill_vending.recommendation_notify explicitly.
    """
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env(uri_env="MONGO_URI")
    db = _mongo_manager.connect()[NOTIFY_DB]
    logger.debug(
        "Using MongoDB collection for recharge notifications",
        extra={"database": NOTIFY_DB, "collection": NOTIFY_COL},
    )
    return db[NOTIFY_COL]


def _find_specific_date(
    last_recharge_date: pd.Timestamp,
    avg_interval_days: float,
    target_dow_int: int,
) -> date:
    """
    Converts a predicted day-of-week (0=Mon...6=Sun) into a specific
    calendar date anchored on the customer's expected next recharge window.
    """
    today         = pd.Timestamp.now().normalize()
    interval      = max(float(avg_interval_days or 7), 1.0)
    expected_date = last_recharge_date + pd.Timedelta(days=interval)
    earliest      = last_recharge_date + pd.Timedelta(days=max(interval * 0.5, 1))
    earliest      = max(earliest, today + pd.Timedelta(days=1))
    days_ahead    = (target_dow_int - earliest.weekday()) % 7
    candidate     = earliest + pd.Timedelta(days=days_ahead)
    while (expected_date - candidate).days > 3:
        candidate += pd.Timedelta(days=7)
    one_week_back = candidate - pd.Timedelta(days=7)
    if one_week_back >= earliest:
        if abs((one_week_back - expected_date).days) < abs((candidate - expected_date).days):
            candidate = one_week_back
    return candidate.date()


def _to_datetime_utc(d: date) -> datetime:
    """Converts a date to a UTC midnight datetime for MongoDB storage."""
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


# ── Activities ─────────────────────────────────────────────────────────────────

@activity.defn
async def fetch_meter_features(meter_number: str) -> Optional[dict]:
    """
    Fetches the most recent feature row for this meter from BigQuery model_ready_v2.
    Returns None if the meter has fewer than MIN_RECHARGES or is not found.

    BigQuery is unchanged here — model_ready_v2 is where all 77 engineered
    features live (rolling window, population density, weather etc.).
    Only the notification write destination changed to MongoDB.
    """
    sql = f"""
        SELECT
            {', '.join(FEATURE_COLS)},
            meter_number,
            CAST(transaction_date AS STRING) AS transaction_date,
            avg_recharge_interval_days,
            n_recharges_total,
            util, state, area
        FROM `{PROJECT_ID}.{DATASET_ID}.model_ready_v3`
        WHERE meter_number = @meter_number
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY meter_number
            ORDER BY transaction_date DESC
        ) = 1
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("meter_number", "STRING", meter_number)
        ]
    )
    df = _bq.query(sql, job_config=job_config).to_dataframe()

    if df.empty:
        logger.warning(
            "fetch_meter_features: meter %s not found in model_ready_v3",
            meter_number,
        )
        return None

    n_recharges = int(df["n_recharges_total"].values[0])
    if n_recharges < MIN_RECHARGES:
        logger.info(
            "fetch_meter_features: meter %s has only %d recharges — skipping",
            meter_number, n_recharges,
        )
        return None

    # Serialise to plain dict for Temporal
    row = df.iloc[0].to_dict()
    for k, v in row.items():
        if isinstance(v, (pd.Timestamp, datetime)):
            row[k] = str(v)
        elif isinstance(v, date):
            row[k] = v.isoformat()
        elif not isinstance(v, str) and pd.isna(v):
            row[k] = None
    return row


@activity.defn
async def predict_and_upsert(
    meter_number: str,
    feature_row:  dict,
) -> dict:
    """
    Runs LightGBM inference on the feature row and upserts the prediction
    into MongoDB staging_bill_vending.recommendation_notify.

    One document per meter_number (filter key).

    Before writing the new prediction, grades the previous one:
      - If previous status = 'pending' and customer bought within ±2 days
        of the predicted date → prediction_correct = True
      - If previous status = 'pending' and customer bought outside ±2 days
        → prediction_correct = False
      - If previous status = 'sent' → scorekeeper already graded it,
        do not overwrite actual_recharge_date or prediction_correct
    """

    # ── Build feature dataframe ────────────────────────────────────────────────
    row_df = pd.DataFrame([feature_row])
    for col in CAT_COLS:
        if col in row_df.columns:
            row_df[col] = row_df[col].astype("category")
    numeric_cols = [c for c in row_df.columns if c not in CAT_COLS]
    row_df[numeric_cols] = (
        row_df[numeric_cols].apply(pd.to_numeric, errors="coerce").astype("float32")
    )

    X = row_df.reindex(columns=FEATURE_COLS)

    # ── Predict top-3 recharge dates ──────────────────────────────────────────
    # _model is a raw lgb.Booster (no sklearn wrapper), so .predict() already
    # returns per-class probabilities; class columns are the day-of-week
    # label indices 0..6 used during training (see DOW_TO_INT).
    proba         = _model.predict(X)[0]
    model_classes = np.arange(len(proba))
    order         = np.argsort(proba)[::-1]

    last_date    = pd.Timestamp(feature_row["transaction_date"])
    avg_interval = float(feature_row.get("avg_recharge_interval_days") or 7)

    predictions = []
    for rank_idx in order[:3]:
        dow_int    = int(model_classes[rank_idx])
        spec_date  = _find_specific_date(last_date, avg_interval, dow_int)
        confidence = round(float(proba[rank_idx]), 4)
        predictions.append((spec_date, confidence))

    predicted_date  = predictions[0][0]
    confidence      = predictions[0][1]
    fallback_date_2 = predictions[1][0] if len(predictions) > 1 else None
    fallback_date_3 = predictions[2][0] if len(predictions) > 2 else None
    last_recharge   = last_date.date()
    now             = datetime.now(timezone.utc)

    # ── Grade previous prediction (Python-side logic) ─────────────────────────
    collection = _get_notification_collection()
    existing   = collection.find_one({"meter_number": meter_number})

    grading_update = {}
    if existing and existing.get("status") == "pending":
        # Previous prediction was pending — customer has now recharged
        # Grade it based on how close actual vs predicted date was
        prev_predicted = existing.get("predicted_recharge_date")
        if isinstance(prev_predicted, datetime):
            prev_predicted_date = prev_predicted.date()
        elif isinstance(prev_predicted, date):
            prev_predicted_date = prev_predicted
        else:
            prev_predicted_date = None

        if prev_predicted_date is not None:
            days_diff  = abs((last_recharge - prev_predicted_date).days)
            is_correct = days_diff <= 2
        else:
            is_correct = False

        grading_update = {
            "actual_recharge_date": _to_datetime_utc(last_recharge),
            "prediction_correct"  : is_correct,
        }
        logger.info(
            "Grading previous prediction for meter %s: predicted=%s actual=%s "
            "days_off=%d correct=%s",
            meter_number,
            prev_predicted_date,
            last_recharge,
            abs((last_recharge - prev_predicted_date).days) if prev_predicted_date else -1,
            is_correct,
        )
    # If status = 'sent', scorekeeper already graded it — do not overwrite

    # ── Build the new prediction document ─────────────────────────────────────
    new_prediction = {
        "meter_number"           : meter_number,
        "util"                   : str(feature_row.get("util",  "") or ""),
        "state"                  : str(feature_row.get("state", "") or ""),
        "area"                   : str(feature_row.get("area",  "") or ""),
        "predicted_recharge_date": _to_datetime_utc(predicted_date),
        "prediction_confidence"  : confidence,
        "fallback_date_2"        : _to_datetime_utc(fallback_date_2) if fallback_date_2 else None,
        "fallback_date_3"        : _to_datetime_utc(fallback_date_3) if fallback_date_3 else None,
        "avg_interval_days"      : avg_interval,
        "last_recharge_date"     : _to_datetime_utc(last_recharge),
        "status"                 : "pending",
        "sent_at"                : None,
        "predicted_at"           : now,
        "updated_at"             : now,
    }

    # Merge grading into the update (only if we graded a pending prediction)
    update_fields = {**new_prediction, **grading_update}

    # ── Upsert into MongoDB ────────────────────────────────────────────────────
    # update_one with upsert=True:
    #   - If document with this meter_number exists → $set updates all fields
    #   - If it does not exist → inserts a new document
    # This is the MongoDB equivalent of the BigQuery MERGE statement.
    result = collection.update_one(
        filter    = {"meter_number": meter_number},
        update    = {"$set": update_fields},
        upsert    = True,
    )

    logger.info(
        "predict_and_upsert: meter=%s predicted=%s confidence=%.1f%% "
        "fallback_2=%s fallback_3=%s matched=%d upserted=%s",
        meter_number,
        predicted_date.isoformat(),
        confidence * 100,
        fallback_date_2.isoformat() if fallback_date_2 else None,
        fallback_date_3.isoformat() if fallback_date_3 else None,
        result.matched_count,
        result.upserted_id,
    )

    return {
        "meter_number"           : meter_number,
        "predicted_recharge_date": predicted_date.isoformat(),
        "prediction_confidence"  : confidence,
        "fallback_date_2"        : fallback_date_2.isoformat() if fallback_date_2 else None,
        "fallback_date_3"        : fallback_date_3.isoformat() if fallback_date_3 else None,
        "last_recharge_date"     : last_recharge.isoformat(),
    }