# workflows/validate_counts_workflow.py
from __future__ import annotations

import os
from datetime import timedelta
from typing import Any, Dict, List

from temporalio import workflow
from common.cutoff import CUTOFF, compute_archive_window


VALIDATION_MODE = (os.getenv("VALIDATION_MODE", "pre_delete") or "").strip().lower()
# allowed: pre_delete | staging_only


@workflow.defn(name="MongoVsBqValidationWorkflow")
class MongoVsBqValidationWorkflow:
    """
    Validates MongoDB vs BigQuery *STAGING* counts for archived (old) data.

    IMPORTANT:
    - If you already deleted archived docs from Mongo, then Mongo vs BQ will NOT match.
      In that case set: VALIDATION_MODE=staging_only
    """

    @workflow.run
    async def run(self) -> Dict[str, Any]:
        config: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            args=(),
            start_to_close_timeout=timedelta(seconds=30),
        )
        if not isinstance(config, dict):
            raise RuntimeError(f"build_mongo_config returned invalid type: {type(config)}")

        date_field = str(config.get("date_field") or "updatedAt")
        time_field = str(config.get("time_field") or date_field)

        now = workflow.now()
        start_ts, end_ts = compute_archive_window(now, CUTOFF)

        # Drive validation from BQ staging tables that exist
        staging_collections: List[str] = await workflow.execute_activity(
            "list_staging_collections",
            args=(),
            start_to_close_timeout=timedelta(minutes=5),
        )
        if not isinstance(staging_collections, list):
            raise RuntimeError(f"list_staging_collections returned invalid type: {type(staging_collections)}")

        # Apply include/exclude filters
        include_raw = str(config.get("collection_include") or "")
        exclude_raw = str(config.get("collection_exclude") or "")
        include = {c.strip() for c in include_raw.split(",") if c.strip()}
        exclude = {c.strip() for c in exclude_raw.split(",") if c.strip()}

        if include:
            staging_collections = [c for c in staging_collections if c in include]
        if exclude:
            staging_collections = [c for c in staging_collections if c not in exclude]

        if not staging_collections:
            return {
                "ok": True,
                "reason": "No staging collections to validate",
                "window": [start_ts, end_ts],
                "cutoff": str(CUTOFF),
                "validation_mode": VALIDATION_MODE,
            }

        # If Mongo has already been deleted, don't try to compare counts.
        if VALIDATION_MODE == "staging_only":
            return {
                "ok": True,
                "reason": "staging_only mode: skipping Mongo vs BQ count comparison",
                "staging_collections": staging_collections,
                "window": [start_ts, end_ts],
                "cutoff": str(CUTOFF),
                "date_field": date_field,
                "time_field": time_field,
                "validation_mode": VALIDATION_MODE,
            }

        # Default: pre_delete comparison (Mongo vs staging)
        results: Dict[str, Any] = await workflow.execute_activity(
            "validate_mongo_vs_bq_counts",
            args=(config, staging_collections, start_ts, end_ts, date_field, time_field),
            start_to_close_timeout=timedelta(minutes=60),
            schedule_to_close_timeout=timedelta(minutes=90),
        )
        if not isinstance(results, dict):
            raise RuntimeError(f"validate_mongo_vs_bq_counts returned invalid type: {type(results)}")

        results["window"] = [start_ts, end_ts]
        results["cutoff"] = str(CUTOFF)
        results["date_field"] = date_field
        results["time_field"] = time_field
        results["validation_mode"] = VALIDATION_MODE
        return results
