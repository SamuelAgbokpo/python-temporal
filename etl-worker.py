# platform-temporal/etl-worker.py
from temporalio.worker import Worker
from temporalio.client import Client
from concurrent.futures import ThreadPoolExecutor
import asyncio
import os
from dotenv import load_dotenv
import logging

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("worker")

# -----------------------------
# Workflows (archive pipeline)
# -----------------------------
from workflows.bq_merge_workflow import BqCompactAllStagingWorkflow
from workflows.bq_load_workflow import BqLoadWorkflow
from workflows.mongo_to_bq_staging_workflow import MongoToBqStagingWorkflow
from workflows.validate_counts_workflow import MongoVsBqValidationWorkflow
from workflows.mongo_delete_workflow import MongoDeleteArchivedWorkflow
from workflows.mongo_archive_orchestrator_workflow import MongoArchiveOrchestratorWorkflow

# -----------------------------
# Activities (archive pipeline)
# -----------------------------
from activities.bq_load_activity import load_all_parquet_to_bq_staging
from activities.bq_snapshot_activity import list_staging_collections
from activities.bq_compact_activity import compact_staging_collection_latest

# IMPORTANT: Only register ONE source of these activity names
from activities.mongo_to_bq_staging_activity import (
    build_mongo_config,
    list_mongo_collections,
    get_earliest_doc_date,
    mongo_month_to_bq_staging,
)

from activities.validate_counts_activity import validate_mongo_vs_bq_counts

from activities.mongo_delete_activity import (
    delete_mongo_archived_batch,
    get_deadletter_count_for_collection,
)

TASK_QUEUE = os.getenv("TASK_QUEUE", "etl-task-queue")


async def main():
    address = os.getenv("TEMPORAL_ADDRESS")
    if not address:
        raise RuntimeError("TEMPORAL_ADDRESS is not set")

    client = await Client.connect(address)

    executor = ThreadPoolExecutor(max_workers=int(os.getenv("WORKER_MAX_THREADS", "10")))
    try:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[
                BqCompactAllStagingWorkflow,
                BqLoadWorkflow,
                MongoToBqStagingWorkflow,
                MongoVsBqValidationWorkflow,
                MongoDeleteArchivedWorkflow,
                MongoArchiveOrchestratorWorkflow,
            ],
            activities=[
                # Mongo -> BQ staging
                build_mongo_config,
                list_mongo_collections,
                get_earliest_doc_date,
                mongo_month_to_bq_staging,

                # staging maintenance
                compact_staging_collection_latest,
                list_staging_collections,

                # optional: parquet loader workflows use this
                load_all_parquet_to_bq_staging,

                # validate + delete
                validate_mongo_vs_bq_counts,
                delete_mongo_archived_batch,
                get_deadletter_count_for_collection,
            ],
            activity_executor=executor,
        )

        logger.info("Archive ETL worker running on task queue '%s'...", TASK_QUEUE)
        await worker.run()
    finally:
        executor.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    asyncio.run(main())
