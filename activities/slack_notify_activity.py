# activities/slack_notify_activity.py

import os
import json
from typing import List, Optional, Dict
from urllib import request, error
from temporalio import activity

# Read webhook from env so we don't hard-code secrets in code
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEB_URL")


@activity.defn(name="send_mongo_sync_slack_alert")
def send_mongo_sync_slack_alert(
    message: str,
    title: str = "Accelerate Dev – MongoDB → BigQuery Sync",
    status: str = "success",
    ok_collections: Optional[List[str]] = None,
    failed_collections: Optional[List[str]] = None,
    rows_per_collection: Optional[Dict[str, int]] = None,
    rows_diff_per_collection: Optional[Dict[str, int]] = None,
    mongo_count_per_collection: Optional[Dict[str, int]] = None,
) -> str:
    """
    Send a structured sync report to Slack via incoming webhook.

    Parameters
    ----------
    message:
        Free-form summary text (we append it in the "Details" section).
    title:
        Title shown at the top of the Slack message.
    status:
        "success" or "warning" (controls icon and wording).
    ok_collections:
        List of successfully processed collections.
    failed_collections:
        List of collections that failed.
    rows_per_collection:
        Mapping collection_name -> total rows in PROD after this run (BigQuery).
    rows_diff_per_collection:
        Mapping collection_name -> (rows_after - rows_before) in PROD.
    mongo_count_per_collection:
        Mapping collection_name -> total docs in MongoDB.
    """
    ok_collections = ok_collections or []
    failed_collections = failed_collections or []
    rows_per_collection = rows_per_collection or {}
    rows_diff_per_collection = rows_diff_per_collection or {}
    mongo_count_per_collection = mongo_count_per_collection or {}

    if not SLACK_WEBHOOK_URL:
        activity.logger.warning(
            "send_mongo_sync_slack_alert: SLACK_WEBHOOK_URL not set; skipping Slack send."
        )
        return "Slack webhook not configured; skipped send."

    total_collections = len(ok_collections) + len(failed_collections)
    status_icon = "✅" if status == "success" else "⚠️"

    # Aggregates
    total_prod_rows = sum(rows_per_collection.values()) if rows_per_collection else None
    total_prod_diff = (
        sum(rows_diff_per_collection.values()) if rows_diff_per_collection else None
    )
    total_mongo_rows = (
        sum(mongo_count_per_collection.values()) if mongo_count_per_collection else None
    )

    total_prod_minus_mongo = None
    if total_prod_rows is not None and total_mongo_rows is not None:
        total_prod_minus_mongo = total_prod_rows - total_mongo_rows

    # Header and high-level stats
    lines = [
        f"*{title}*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"*Status:* {status_icon} "
        f"{'Successful' if status == 'success' else 'Completed with Warnings'}",
        f"*Collections Processed:* {total_collections}",
        f"*Succeeded:* {len(ok_collections)}",
        f"*Failed:* {len(failed_collections)}",
    ]

    if total_mongo_rows is not None:
        lines.append(f"*Total Rows in Mongo (all collections):* {total_mongo_rows}")
    if total_prod_rows is not None:
        lines.append(f"*Total Rows in PROD (all collections):* {total_prod_rows}")
    if total_prod_minus_mongo is not None:
        lines.append(f"*Mongo vs PROD Diff (PROD - Mongo):* {total_prod_minus_mongo:+d}")
    if total_prod_diff is not None:
        lines.append(f"*Total Row Change vs Previous:* {total_prod_diff:+d}")

    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

    # Successful collections list, with per-collection metrics
    if ok_collections:
        ok_block_lines: List[str] = []
        for c in ok_collections:
            mongo_count = mongo_count_per_collection.get(c)
            prod_rows = rows_per_collection.get(c)
            diff_prev = rows_diff_per_collection.get(c)
            prod_minus_mongo = (
                prod_rows - mongo_count
                if (mongo_count is not None and prod_rows is not None)
                else None
            )

            parts: List[str] = [c]

            if mongo_count is not None:
                parts.append(f"mongo={mongo_count}")
            if prod_rows is not None:
                parts.append(f"prod={prod_rows}")
            if prod_minus_mongo is not None:
                parts.append(f"Δ(P-M)={prod_minus_mongo:+d}")
            if diff_prev is not None:
                parts.append(f"Δday={diff_prev:+d}")

            ok_block_lines.append("• " + " — ".join(parts))

        lines.append("*Successful Collections:*")
        lines.append("\n".join(ok_block_lines))

    # Failed collections list
    if failed_collections:
        fail_block = "\n".join(f"• {c}" for c in failed_collections)
        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append("*Failed Collections:*")
        lines.append(fail_block)

    # ETL notes + raw summary
    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    lines.append("*ETL Notes:*")
    lines.append("Daily MongoDB → BigQuery sync for *Accelerate Dev* environment.")
    if message:
        lines.append("")  # blank line
        lines.append("*Details:*")
        lines.append(message)

    formatted_message = "\n".join(lines)

    payload = {"text": formatted_message}
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(
        SLACK_WEBHOOK_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            activity.logger.info(
                "Slack notification sent. HTTP %s, response=%s",
                resp.status,
                body[:200],
            )
            return f"Slack notification sent. HTTP {resp.status}"
    except error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")[:500]
        activity.logger.error(
            "Slack HTTPError: status=%s, body=%s",
            e.code,
            err_body,
        )
        return f"Slack HTTPError: {e}"
    except Exception as e:  # noqa: BLE001
        activity.logger.error("Slack send failed: %s", e)
        return f"Slack send failed: {e}"
