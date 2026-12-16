# workflows/mongo_incremental_snapshot_workflow.py

from datetime import timedelta
from typing import List, Optional

from temporalio import workflow


@workflow.defn(name="MongoIncrementalSnapshotWorkflow")
class MongoIncrementalSnapshotWorkflow:
    @workflow.run
    async def run(self, collections: Optional[List[str]] = None) -> str:
        """
        Incremental snapshot workflow (no validation, no Slack):

        - If 'collections' is provided: incrementally MERGE only those collections.
          (Names are base names, e.g. 'providers', 'bill_payment_transaction_items'.)

        - If 'collections' is None or empty: discover all staging tables (stg_*)
          and incrementally MERGE all of them.

        For each collection C, this workflow calls:
          incremental_merge_collection_from_staging(C)
        """
        # 1) Discover collections from staging if not provided
        if not collections:
            collections = await workflow.execute_activity(
                "list_staging_collections",
                args=(),
                start_to_close_timeout=timedelta(minutes=5),
            )

        if not collections:
            msg = "MongoIncrementalSnapshotWorkflow: No collections found in staging."
            workflow.logger.info(msg)
            return msg

        workflow.logger.info(
            "MongoIncrementalSnapshotWorkflow: starting incremental MERGE for %d collections: %s",
            len(collections),
            ", ".join(collections),
        )

        summaries: List[str] = []

        # 2) Run incremental MERGE per collection (sequentially)
        for collection in collections:
            workflow.logger.info(
                "MongoIncrementalSnapshotWorkflow: merging collection=%s",
                collection,
            )

            result = await workflow.execute_activity(
                "incremental_merge_collection_from_staging",
                args=(collection,),
                start_to_close_timeout=timedelta(minutes=30),
            )

            summaries.append(result)

        final_summary = (
            f"MongoIncrementalSnapshotWorkflow completed. "
            f"collections_count={len(collections)}"
        )
        workflow.logger.info("%s. Details: %s", final_summary, " | ".join(summaries))
        return final_summary
