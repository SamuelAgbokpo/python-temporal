# workflows/bq_merge_workflow.py
from __future__ import annotations

from datetime import timedelta
from typing import List, Optional

from temporalio import workflow


@workflow.defn(name="BqMergeProvidersWorkflow")
class BqMergeProvidersWorkflow:
    @workflow.run
    async def run(self) -> str:
        result: str = await workflow.execute_activity(
            "merge_providers_from_staging",
            args=(),
            start_to_close_timeout=timedelta(minutes=30),
        )
        workflow.logger.info("BqMergeProvidersWorkflow result: %s", result)
        return result


@workflow.defn(name="BqMergeCollectionWorkflow")
class BqMergeCollectionWorkflow:
    @workflow.run
    async def run(self, collection: str) -> str:
        result: str = await workflow.execute_activity(
            "merge_collection_from_staging",
            args=(collection,),
            start_to_close_timeout=timedelta(minutes=30),
        )
        workflow.logger.info("BqMergeCollectionWorkflow result for %s: %s", collection, result)
        return result


@workflow.defn(name="BqMergeAllCollectionsWorkflow")
class BqMergeAllCollectionsWorkflow:
    @workflow.run
    async def run(self, collections: Optional[List[str]] = None) -> str:
        if not collections:
            collections = await workflow.execute_activity(
                "list_staging_collections",
                args=(),
                start_to_close_timeout=timedelta(minutes=5),
            )

        if not collections:
            return "No staging collections found (no stg_* tables)."

        for c in collections:
            await workflow.execute_activity(
                "merge_collection_from_staging",
                args=(c,),
                start_to_close_timeout=timedelta(minutes=30),
            )

        return f"MERGE all collections completed. collections_count={len(collections)}"


@workflow.defn(name="BqCompactAllStagingWorkflow")
class BqCompactAllStagingWorkflow:
    @workflow.run
    async def run(self, collections: Optional[List[str]] = None) -> str:
        if not collections:
            collections = await workflow.execute_activity(
                "list_staging_collections",
                args=(),  # ✅ no args needed now
                start_to_close_timeout=timedelta(minutes=5),
            )

        if not collections:
            return "No stg_* tables found."

        for c in collections:
            await workflow.execute_activity(
                "compact_staging_collection_latest",
                args=(c,),
                start_to_close_timeout=timedelta(minutes=60),
                schedule_to_close_timeout=timedelta(minutes=90),
            )

        return f"COMPACT all done. collections={len(collections)}"
