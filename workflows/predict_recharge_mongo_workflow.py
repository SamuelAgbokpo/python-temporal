"""
workflows/predict_recharge_mongo_workflow.py
==============================================
PredictRechargeMongoWorkflow — identical to PredictRechargeWorkflow except
the feature row is fetched from MongoDB staging_bill_vending.model_features
(via the gcs_mongodb_dag Airflow pipeline) instead of BigQuery
model_ready_v2. Writes to the same MongoDB recommendation_notify
collection as the BigQuery-features workflow.

This workflow is SHORT-LIVED — it starts, does its work, and exits.
"""

import logging
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities.predict_recharge_mongo_activities import (
        fetch_meter_features_mongo,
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
class PredictRechargeMongoWorkflow:
    """
    Mongo-features variant of PredictRechargeWorkflow. Same payload shape
    as PredictRechargeWorkflow — only the feature source differs.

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
    """

    @workflow.run
    async def run(self, payload: dict) -> None:
        meter_number = payload.get("meter_number")

        if not meter_number:
            workflow.logger.error(
                "PredictRechargeMongoWorkflow received payload with no meter_number: %s",
                payload,
            )
            return

        workflow.logger.info(
            "PredictRechargeMongoWorkflow started for meter %s", meter_number
        )

        # ── Step 1: Fetch feature row from MongoDB model_features ──────────────
        feature_row = await workflow.execute_activity(
            fetch_meter_features_mongo,
            args                    = [meter_number],
            start_to_close_timeout  = timedelta(minutes=2),
            retry_policy            = ACTIVITY_RETRY,
        )

        if feature_row is None:
            workflow.logger.info(
                "Meter %s not in model_features or insufficient history — skipping.",
                meter_number,
            )
            return

        # ── Step 2: Predict and UPSERT ───────────────────────────────────────────
        result = await workflow.execute_activity(
            predict_and_upsert,
            args                   = [meter_number, feature_row],
            start_to_close_timeout = timedelta(minutes=3),
            retry_policy           = ACTIVITY_RETRY,
        )

        workflow.logger.info(
            "PredictRechargeMongoWorkflow complete for meter %s → reminder set for %s (%.1f%%)",
            meter_number,
            result["predicted_recharge_date"],
            result["prediction_confidence"] * 100,
        )
