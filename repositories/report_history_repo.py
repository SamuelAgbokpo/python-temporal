from __future__ import annotations

from typing import Any, Dict

import logging
import os

from clients.mongo_client import MongoClientManager

logger = logging.getLogger(__name__)


def _get_report_collection():
    manager = MongoClientManager.from_env()
    db = manager.get_database()
    collection_name = os.getenv("REPORT_HISTORY_COLLECTION", "weekly_newsletter_report_items")
    logger.info(
        "Using report history collection",
        extra={"collection": collection_name, "database": manager.database},
    )
    return db[collection_name]


def save_report(payload: Dict[str, Any]) -> str:
    collection = _get_report_collection()
    logger.info(
        "Saving report history payload",
        extra={"report_type": payload.get("report_type"), "report_name": payload.get("report_name")},
    )
    result = collection.insert_one(payload)
    logger.info("Report history payload saved", extra={"inserted_id": str(result.inserted_id)})
    return str(result.inserted_id)


def fetch_report_history(report_type: str, limit: int = 60) -> list[Dict[str, Any]]:
    collection = _get_report_collection()
    cursor = (
        collection.find(
            {"report_type": report_type},
            {"generated_at": 1, "period_start": 1, "period_end": 1, "summary": 1},
        )
        .sort("generated_at", -1)
        .limit(limit)
    )
    return list(cursor)
