# activities/mongo_sync_slack_activity.py

from __future__ import annotations

import os
import json
import logging
from typing import Dict, List

import requests
from temporalio import activity

logger = logging.getLogger("mongo_sync_slack")
logger.setLevel(logging.INFO)

# Either set this in env or hardcode if DevOps is okay with it
SLACK_WEBHOOK_URL = os.getenv(
    "SLACK_WEB_URL",
    # Fallback to the URL you provided (dev-only)
    "https://hooks.slack.com/services/..."
)


@activity.defn(name="send_mongo_sync_slack_alert")
def send_mongo_sync_slack_alert(
    message: str,
    title: str,
    status: str,
    ok_collections: List[str],
    failed_collections: List[str],
    rows_per_collection: Dict[str, int],
    rows_diff_per_collection: Dict[str, int],
    mongo_count_per_collection: Dict[str, int],
    validation_as_of_per_collection: Dict[str, str],
) -> None:
    """
    Send a Slack summary for Mongo → BigQuery sync.

    Arguments:
      - message: high-level textual summary (multi-line)
      - title: Slack title, e.g. "Accelerate Dev – MongoDB → BigQuery Full Snapshot"
      - status: "success" | "warning" (controls emoji/color)
      - ok_collections: list of collections successfully processed
      - failed_collections: list of collections that failed
      - rows_per_collection: prod row counts AFTER snapshot/merge
      - rows_diff_per_collection: prod row delta vs previous run
      - mongo_count_per_collection: Mongo row counts up to validation horizon
      - validation_as_of_per_collection: per-collection max(updatedAt) in PROD (ISO str)
    """
    if not SLACK_WEBHOOK_URL or SLACK_WEBHOOK_URL.startswith("https://hooks.slack.com/services/..."):
        logger.warning(
            "send_mongo_sync_slack_alert: SLACK_WEBHOOK_URL is not configured; skipping alert."
        )
        return

    # Overall totals for collections that have validation
    total_mongo = sum(mongo_count_per_collection.get(c, 0) for c in ok_collections)
    total_prod = sum(rows_per_collection.get(c, 0) for c in ok_collections)
    total_diff = total_prod - total_mongo

    total_rows_change = sum(rows_diff_per_collection.get(c, 0) for c in ok_collections)

    if status == "success":
        status_emoji = ":white_check_mark:"
        header_color = "#2ecc71"
    else:
        status_emoji = ":warning:"
        header_color = "#f1c40f"

    # Build per-collection lines, sorted by name
    details_lines: List[str] = []
    for coll in sorted(ok_collections):
        prod_rows = rows_per_collection.get(coll, 0)
        mongo_rows = mongo_count_per_collection.get(coll, 0)
        diff = prod_rows - mongo_rows
        day_delta = rows_diff_per_collection.get(coll, 0)
        as_of = validation_as_of_per_collection.get(coll, "n/a")

        # If no mongo_count (validation skipped), show "n/a"
        if coll not in mongo_count_per_collection:
            line = (
                f"• {coll} — prod={prod_rows} — mongo=n/a — Δ(P-M)=n/a — Δday={day_delta} — as_of=n/a"
            )
        else:
            line = (
                f"• {coll} — mongo={mongo_rows} — prod={prod_rows} — "
                f"Δ(P-M)={diff:+d} — Δday={day_delta:+d} — as_of={as_of}"
            )
        details_lines.append(line)

    if failed_collections:
        fail_lines = ", ".join(failed_collections)
    else:
        fail_lines = "None"

    text_summary = (
        f"*{title}*\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Status: {status_emoji} {'Successful' if status == 'success' else 'Completed with warnings'}\n"
        f"Collections Processed: {len(ok_collections) + len(failed_collections)}\n"
        f"Succeeded: {len(ok_collections)}\n"
        f"Failed: {len(failed_collections)} ({fail_lines})\n"
        f"Total Rows in Mongo (validated window): {total_mongo}\n"
        f"Total Rows in PROD (same window): {total_prod}\n"
        f"Mongo vs PROD Diff (PROD - Mongo): {total_diff:+d}\n"
        f"Total Row Change vs Previous: {total_rows_change:+d}\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
    )

    if details_lines:
        text_summary += "Per-collection:\n" + "\n".join(details_lines) + "\n"

    text_summary += (
        "━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "*ETL Notes:*\n"
        "Validation is performed *per collection* up to that collection's "
        "max(`updatedAt`) present in BigQuery PROD. Newer Mongo data beyond "
        "that horizon will be validated after it is ingested.\n\n"
        f"Details:\n{message}"
    )

    payload = {
        "attachments": [
            {
                "color": header_color,
                "text": text_summary,
                "mrkdwn_in": ["text"],
            }
        ]
    }

    try:
        resp = requests.post(
            SLACK_WEBHOOK_URL,
            data=json.dumps(payload),
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        if resp.status_code >= 300:
            logger.error(
                "send_mongo_sync_slack_alert: Slack returned %s: %s",
                resp.status_code,
                resp.text,
            )
        else:
            logger.info("send_mongo_sync_slack_alert: Slack notification sent.")
    except Exception as e:  # noqa: BLE001
        logger.error("send_mongo_sync_slack_alert: Error sending to Slack: %s", e)
