"""
workflows/predict_recharge_workflow.py
=======================================
PredictRechargeWorkflow — called by the backend on every transaction.

Flow:
  1. Backend calls this workflow with the transaction payload
  2. Workflow fetches the meter's latest feature row from BigQuery
  3. Runs LightGBM prediction → top-3 specific recharge dates
  4. UPSERTs one row into BigQuery scheduled_notifications
  5. Returns nothing — fire and forget

This workflow is SHORT-LIVED — it starts, does its work (typically
5-10 seconds), and exits. It is NOT the long-running daily postman.
That is a separate workflow (RechargeReminderWorkflow).
"""

import logging
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities.predict_recharge_activities import (
        fetch_meter_features,
        predict_and_upsert,
    )

logger = logging.getLogger(__name__)

ACTIVITY_RETRY = RetryPolicy(
    initial_interval    = timedelta(seconds=5),
    backoff_coefficient = 2.0,
    maximum_interval    = timedelta(minutes=2),
    maximum_attempts    = 3,
)


@workflow.defn
class PredictRechargeWorkflow:
    """
    Called by the backend transaction service once per transaction.

    Expected payload (dict):
    {
        "meter_number"      : "45053876467",   ← required
        "amount"            : 1000.0,
        "unit"              : 14.7,
        "util"              : "IKEDC",
        "platform"          : "api",
        "tariff_band"       : "residential_r2",
        "meter_debt"        : 0.0,
        "customer_address"  : "14 ALLEN AVENUE IKEJA LAGOS",
        "customer_district" : "IKEJA",
        "timestamp"         : "2026-07-09T09:30:00Z"
    }

    Returns: None  (fire and forget — backend does not wait)
    """

    @workflow.run
    async def run(self, payload: dict) -> None:
        meter_number = payload.get("meter_number")

        if not meter_number:
            workflow.logger.error(
                "PredictRechargeWorkflow received payload with no meter_number: %s",
                payload,
            )
            return

        workflow.logger.info(
            "PredictRechargeWorkflow started for meter %s", meter_number
        )

        # ── Step 1: Fetch feature row from BigQuery ────────────────────────────
        # We fetch from model_ready_v2 — the pre-engineered feature table.
        # The transaction that just happened will appear in this table after
        # the ETL pipeline next runs (every 15 min). For meters we have never
        # seen before, this returns None and we skip — they will be picked up
        # on the next transaction once they have enough history.
        feature_row = await workflow.execute_activity(
            fetch_meter_features,
            args            = [meter_number],
            start_to_close_timeout = timedelta(minutes=2),
            retry_policy    = ACTIVITY_RETRY,
        )

        if feature_row is None:
            workflow.logger.info(
                "Meter %s not in model_ready_v2 or insufficient history — skipping.",
                meter_number,
            )
            return

        # ── Step 2: Predict and UPSERT ─────────────────────────────────────────
        result = await workflow.execute_activity(
            predict_and_upsert,
            args            = [meter_number, feature_row],
            start_to_close_timeout = timedelta(minutes=3),
            retry_policy    = ACTIVITY_RETRY,
        )

        workflow.logger.info(
            "PredictRechargeWorkflow complete for meter %s → reminder set for %s (%.1f%%)",
            meter_number,
            result["predicted_recharge_date"],
            result["prediction_confidence"] * 100,
        )