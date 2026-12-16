"""
workflows/recharge_reminder_mongo_workflow.py
================================================
RechargeReminderMongoWorkflow — the postman for notifications produced by
PredictRechargeMongoWorkflow.

This is a distinctly-named twin of RechargeReminderWorkflow so it can be
scheduled independently, but it deliberately imports the SAME activities
from activities.recharge_reminder_activities rather than duplicating that
code: fetch_due_notifications / send_notification_batch /
mark_notifications_sent / update_scorekeeper_results are all agnostic to
which predict workflow created a given recommendation_notify document
(BigQuery-features or Mongo-features), so there is nothing to actually
change on the reminder side. Only run ONE of RechargeReminderWorkflow /
RechargeReminderMongoWorkflow at a time — both read the same
recommendation_notify collection, so scheduling both would double-send
notifications.
"""

import os
import logging
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities.recharge_reminder_activities import (
        fetch_due_notifications,
        send_notification_batch,
        mark_notifications_sent,
        update_scorekeeper_results,
    )

logger     = logging.getLogger(__name__)
BATCH_SIZE = int(os.getenv("REMINDER_BATCH_SIZE", "500"))

ACTIVITY_RETRY = RetryPolicy(
    initial_interval    = timedelta(seconds=10),
    backoff_coefficient = 2.0,
    maximum_interval    = timedelta(minutes=5),
    maximum_attempts    = 5,
)


@workflow.defn
class RechargeReminderMongoWorkflow:
    """
    Postman workflow for the Mongo-features prediction path.
    1. Fetch all pending notifications due today
    2. Send in batches, stamp each batch immediately after sending
    3. Run the scorekeeper for recent outcomes
    """

    @workflow.run
    async def run(self, reminder_date: str = "") -> dict:
        if not reminder_date:
            reminder_date = workflow.now().date().isoformat()

        workflow.logger.info(
            "RechargeReminderMongoWorkflow starting for %s", reminder_date
        )

        # ── Step 1: Fetch due notifications ───────────────────────────────────
        all_records = await workflow.execute_activity(
            fetch_due_notifications,
            args                   = [reminder_date],
            start_to_close_timeout = timedelta(minutes=10),
            retry_policy           = ACTIVITY_RETRY,
        )

        if not all_records:
            workflow.logger.info(
                "No pending notifications for %s.", reminder_date
            )
            return {
                "reminder_date": reminder_date,
                "total_sent"   : 0,
                "total_failed" : 0,
            }

        workflow.logger.info(
            "%d notifications to deliver for %s",
            len(all_records), reminder_date,
        )

        # ── Step 2: Send in batches ────────────────────────────────────────────
        total_sent   = 0
        total_failed = 0

        for batch_start in range(0, len(all_records), BATCH_SIZE):
            batch = all_records[batch_start : batch_start + BATCH_SIZE]

            results = await workflow.execute_activity(
                send_notification_batch,
                args                   = [batch],
                start_to_close_timeout = timedelta(minutes=5),
                retry_policy           = ACTIVITY_RETRY,
            )

            # Stamp immediately after sending — crash safety guarantee
            stamp = await workflow.execute_activity(
                mark_notifications_sent,
                args                   = [results],
                start_to_close_timeout = timedelta(minutes=5),
                retry_policy           = ACTIVITY_RETRY,
            )

            total_sent   += stamp.get("stamped_sent",   0)
            total_failed += stamp.get("stamped_failed",  0)

            workflow.logger.info(
                "Batch %d–%d: %d sent, %d failed",
                batch_start,
                batch_start + len(batch),
                stamp.get("stamped_sent",  0),
                stamp.get("stamped_failed", 0),
            )

        # ── Step 3: Scorekeeper ────────────────────────────────────────────────
        try:
            score = await workflow.execute_activity(
                update_scorekeeper_results,
                args                   = [7],
                start_to_close_timeout = timedelta(minutes=15),
                retry_policy           = ACTIVITY_RETRY,
            )
            meters_scored = score.get("meters_scored", 0)
        except Exception as exc:
            workflow.logger.warning("Scorekeeper failed (non-fatal): %s", exc)
            meters_scored = 0

        summary = {
            "reminder_date"    : reminder_date,
            "total_due"        : len(all_records),
            "total_sent"       : total_sent,
            "total_failed"     : total_failed,
            "meters_scored"    : meters_scored,
            "success_rate_pct" : round(total_sent / max(len(all_records), 1) * 100, 1),
        }
        workflow.logger.info("RechargeReminderMongoWorkflow complete: %s", summary)
        return summary
