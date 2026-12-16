# workflows/bq_load_workflow.py
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from temporalio import workflow


@workflow.defn(name="BqLoadWorkflow")
class BqLoadWorkflow:
    @workflow.run
    async def run(self, max_files: Optional[int] = None) -> str:
        """
        Workflow that triggers the BigQuery staging load activity.

        It scans GCS for Parquet files under mongo_raw/... and loads them
        into partitioned BigQuery staging tables.

        :param max_files:
            - None  -> load all matching parquet files
            - int   -> only load up to that many files (useful for testing)
        """
        result: str = await workflow.execute_activity(
            "load_all_parquet_to_bq_staging",
            args=(max_files,),
            start_to_close_timeout=timedelta(minutes=60),
        )

        workflow.logger.info("BQ load workflow result: %s", result)
        return result
