# workflows/bq_snapshot_workflow.py

from datetime import timedelta
from temporalio import workflow


@workflow.defn(name="BqSnapshotWorkflow")
class BqSnapshotWorkflow:
    @workflow.run
    async def run(self, collection: str) -> str:
        """
        Generic workflow that triggers the BigQuery snapshot for a given collection.

        - collection: Mongo collection name (e.g. "providers",
          "bill_payment_transaction_items", etc.)

        It calls the 'snapshot_collection_from_staging' activity, which:
        - Reads from mongo_staging.stg_<collection>
        - Rebuilds mongo_prod.<collection> as a full snapshot.
        """
        result: str = await workflow.execute_activity(
            "snapshot_collection_from_staging",
            args=(collection,),
            start_to_close_timeout=timedelta(minutes=30),
        )

        workflow.logger.info(
            "BqSnapshotWorkflow result for collection=%s: %s",
            collection,
            result,
        )
        return result
