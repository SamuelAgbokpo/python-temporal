# workflows/mongo_full_snapshot_workflow.py

from datetime import timedelta
from typing import List, Optional

from temporalio import workflow


@workflow.defn(name="MongoFullSnapshotWorkflow")
class MongoFullSnapshotWorkflow:
    @workflow.run
    async def run(self, collections: Optional[List[str]] = None) -> str:
        """
        Full snapshot workflow (no validation, no Slack):

        - If 'collections' is provided: snapshot only those collection names.
          (Names are raw base names, e.g. 'providers',
          'bill_payment_transaction_items', etc.)

        - If 'collections' is None or empty: automatically discover all
          staging tables (stg_*) in mongo_staging and snapshot all of them.

        For each collection C, this workflow calls:
          snapshot_collection_from_staging(C)
        which rebuilds mongo_prod.<C> as a full snapshot.
        """
        # 1) Discover collections if not explicitly provided
        if not collections:
            collections = await workflow.execute_activity(
                "list_staging_collections",
                args=(),
                start_to_close_timeout=timedelta(minutes=5),
            )

        if not collections:
            msg = "MongoFullSnapshotWorkflow: No collections found in staging."
            workflow.logger.info(msg)
            return msg

        workflow.logger.info(
            "MongoFullSnapshotWorkflow: starting snapshot for %d collections: %s",
            len(collections),
            ", ".join(collections),
        )

        summaries: List[str] = []

        # 2) Snapshot each collection sequentially (simpler & safer)
        for collection in collections:
            workflow.logger.info(
                "MongoFullSnapshotWorkflow: snapshotting collection=%s",
                collection,
            )

            result = await workflow.execute_activity(
                "snapshot_collection_from_staging",
                args=(collection,),
                start_to_close_timeout=timedelta(minutes=30),
            )

            summaries.append(result)

        final_summary = (
            f"MongoFullSnapshotWorkflow completed. "
            f"collections_count={len(collections)}"
        )
        workflow.logger.info("%s. Details: %s", final_summary, " | ".join(summaries))
        return final_summary
