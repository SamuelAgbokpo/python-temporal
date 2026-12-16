"""
activities/recharge_reminder_activities.py
==========================================
Activities for the daily RechargeReminderWorkflow (the postman).

All four activities now use MongoDB staging_bill_vending.recommendation_notify.
update_scorekeeper_results still queries BigQuery for actual recharge dates
(that data lives in BigQuery) then updates MongoDB with the outcome.

Activities:
  fetch_due_notifications    — reads today's pending docs from MongoDB
  send_notification_batch    — sends one batch (push/SMS/WhatsApp)
  mark_notifications_sent    — stamps sent docs in MongoDB
  update_scorekeeper_results — reads actual dates from BigQuery, updates MongoDB
"""

import os
import logging
from datetime import date, datetime, timezone, timedelta
from typing import Optional

from google.cloud import bigquery
from pymongo.collection import Collection
from temporalio import activity

from clients.mongo_client import MongoClientManager

logger = logging.getLogger(__name__)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


PROJECT_ID = _env("GCP_PROJECT",               "engineering-data-467714")
DATASET_ID = _env("BQ_DATASET",                "features")
NOTIFY_DB  = _env("RECHARGE_NOTIFICATION_DB",  "staging_bill_vending")
NOTIFY_COL = _env("RECHARGE_NOTIFICATION_COL", "recommendation_notify")

_mongo_manager: MongoClientManager | None = None
_bq = bigquery.Client(project=PROJECT_ID)


def _get_notification_collection() -> Collection:
    """
    Returns the MongoDB collection for recharge notifications.
    Matches the MongoClientManager pattern used across the codebase.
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


def _date_to_range(date_str: str):
    """
    Converts a "YYYY-MM-DD" string into a UTC midnight-to-midnight
    datetime range for querying MongoDB date fields.
    """
    d   = date.fromisoformat(date_str)
    gte = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=timezone.utc)
    lt  = datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
    return gte, lt


def _doc_to_dict(doc: dict) -> dict:
    """
    Converts a MongoDB document to a plain JSON-serialisable dict
    so Temporal can serialise it between activities.
    Converts datetime objects → ISO strings and removes _id field.
    """
    out = {}
    for k, v in doc.items():
        if k == "_id":
            continue
        elif isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, date):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


# ── Activities ─────────────────────────────────────────────────────────────────

@activity.defn
async def fetch_due_notifications(
    reminder_date: str,
    batch_size:    int = 100_000,
) -> list[dict]:
    """
    Reads all pending notification documents from MongoDB where
    predicted_recharge_date falls on reminder_date and status = 'pending'.

    Only returns pending docs — already-sent docs are never re-fetched
    even if the workflow replays. This is the idempotency guarantee.
    """
    gte, lt = _date_to_range(reminder_date)
    collection = _get_notification_collection()

    cursor = collection.find(
        {
            "predicted_recharge_date": {"$gte": gte, "$lte": lt},
            "status"                 : "pending",
        }
    ).limit(batch_size)

    records = [_doc_to_dict(doc) for doc in cursor]

    logger.info(
        "fetch_due_notifications: %d pending documents for %s",
        len(records), reminder_date,
    )
    return records


@activity.defn
async def send_notification_batch(records: list[dict]) -> list[dict]:
    """
    Sends one batch of notifications.
    Errors are isolated per record — one failure does not stop the batch.
    The postman keeps delivering even if one address is bad.
    """
    results = []
    for r in records:
        meter_number = r.get("meter_number", "unknown")
        try:
            predicted_date = r.get("predicted_recharge_date", "")[:10]
            confidence     = float(r.get("prediction_confidence") or 0) * 100

            # TODO: replace this log with your real notification provider call
            # e.g. push notification, SMS gateway, or WhatsApp Cloud API
            logger.info(
                "SEND meter=%s reminder_date=%s confidence=%.1f%%",
                meter_number, predicted_date, confidence,
            )

            results.append({
                "meter_number": meter_number,
                "success"     : True,
                "error"       : None,
            })

        except Exception as exc:
            logger.error(
                "FAILED meter=%s error=%s", meter_number, exc
            )
            results.append({
                "meter_number": meter_number,
                "success"     : False,
                "error"       : str(exc),
            })

    sent   = sum(1 for r in results if r["success"])
    failed = len(results) - sent
    logger.info(
        "send_notification_batch: %d sent, %d failed (batch size=%d)",
        sent, failed, len(records),
    )
    return results


@activity.defn
async def mark_notifications_sent(results: list[dict]) -> dict:
    """
    Stamps successfully sent documents with status='sent' and the current
    timestamp. Failed documents are stamped status='failed'.

    This is the ✔ stamp on the page — the idempotency guarantee.
    A document stamped 'sent' will never appear in fetch_due_notifications
    again, even if the workflow crashes and replays.
    """
    sent_meters   = [r["meter_number"] for r in results if r["success"]]
    failed_meters = [r["meter_number"] for r in results if not r["success"]]
    now           = datetime.now(timezone.utc)

    collection = _get_notification_collection()

    if sent_meters:
        collection.update_many(
            filter = {
                "meter_number": {"$in": sent_meters},
                "status"      : "pending",   # only stamp pending docs
            },
            update = {
                "$set": {
                    "status"    : "sent",
                    "sent_at"   : now,
                    "updated_at": now,
                }
            },
        )

    if failed_meters:
        collection.update_many(
            filter = {
                "meter_number": {"$in": failed_meters},
                "status"      : "pending",
            },
            update = {
                "$set": {
                    "status"    : "failed",
                    "updated_at": now,
                }
            },
        )

    logger.info(
        "mark_notifications_sent: stamped %d sent, %d failed",
        len(sent_meters), len(failed_meters),
    )
    return {
        "stamped_sent"  : len(sent_meters),
        "stamped_failed": len(failed_meters),
    }


@activity.defn
async def update_scorekeeper_results(days_lookback: int = 7) -> dict:
    """
    Grades notifications sent in the last N days.

    Step 1: Query BigQuery for actual recharge dates
            (this data lives in BigQuery record_base_enriched)

    Step 2: For each meter that has an actual recharge date,
            update the MongoDB document with:
              actual_recharge_date = when they actually recharged
              prediction_correct   = True if within ±2 days of predicted date

    Only updates documents with status='sent' and no existing
    actual_recharge_date (so we never overwrite a previously graded result).
    """
    # ── Step 1: Get actual recharge dates from BigQuery ────────────────────────
    sql = f"""
        SELECT
            meter_number,
            MAX(transaction_date) AS actual_recharge_date
        FROM `{PROJECT_ID}.{DATASET_ID}.record_base_enriched`
        WHERE transaction_date >= DATE_SUB(CURRENT_DATE(), INTERVAL @days DAY)
        GROUP BY meter_number
    """
    job_config = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("days", "INT64", days_lookback)
    ])
    df = _bq.query(sql, job_config=job_config).to_dataframe()

    if df.empty:
        logger.info("update_scorekeeper_results: no recharge data for lookback period")
        return {"meters_scored": 0}

    actual_map = {
        row["meter_number"]: row["actual_recharge_date"]
        for _, row in df.iterrows()
        if row["actual_recharge_date"] is not None
    }

    if not actual_map:
        return {"meters_scored": 0}

    # ── Step 2: Update MongoDB with grading results ────────────────────────────
    collection  = _get_notification_collection()
    scored      = 0
    now         = datetime.now(timezone.utc)

    for meter_number, actual_date_raw in actual_map.items():
        # Normalise actual date
        if hasattr(actual_date_raw, "date"):
            actual_date = actual_date_raw.date()
        elif isinstance(actual_date_raw, date):
            actual_date = actual_date_raw
        else:
            continue

        # Find the sent document for this meter that has not been graded yet
        doc = collection.find_one({
            "meter_number"       : meter_number,
            "status"             : "sent",
            "actual_recharge_date": None,
        })
        if not doc:
            continue

        # Grade the prediction
        predicted_raw = doc.get("predicted_recharge_date")
        if isinstance(predicted_raw, datetime):
            predicted_date = predicted_raw.date()
        elif isinstance(predicted_raw, date):
            predicted_date = predicted_raw
        else:
            continue

        days_off   = abs((actual_date - predicted_date).days)
        is_correct = days_off <= 2

        actual_dt = datetime(
            actual_date.year, actual_date.month, actual_date.day,
            tzinfo=timezone.utc
        )

        collection.update_one(
            filter = {
                "meter_number"        : meter_number,
                "status"              : "sent",
                "actual_recharge_date": None,
            },
            update = {
                "$set": {
                    "actual_recharge_date": actual_dt,
                    "prediction_correct"  : is_correct,
                    "updated_at"          : now,
                }
            },
        )
        scored += 1

        logger.debug(
            "Scored meter=%s predicted=%s actual=%s days_off=%d correct=%s",
            meter_number, predicted_date, actual_date, days_off, is_correct,
        )

    logger.info("update_scorekeeper_results: scored %d meters", scored)
    return {"meters_scored": scored}
