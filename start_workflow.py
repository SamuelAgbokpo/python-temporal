# start_workflow.py

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy

from workflows.workflows import PowerTransactionWorkflow
from workflows.wallet_slack_workflow import WalletReversalSlackWorkflow
# from workflows.wallet_balance import ProviderBalanceAlertWorkflow
from workflows.acme_wallet_workflow import ACMEWalletBalanceWorkflow
from workflows.legacy_contoso_transaction_summary import (
    LegacyTransactionSummarySlackAlertWorkflow,
)

from workflows.mongo_export_workflow import MongoExportWorkflow
from workflows.bq_load_workflow import BqLoadWorkflow
from workflows.mongo_full_snapshot_workflow import MongoFullSnapshotWorkflow
from workflows.mongo_incremental_snapshot_workflow import MongoIncrementalSnapshotWorkflow
from workflows.report_generation_workflow import ReportGenerationWorkflow
from workflows.operation_report_workflow import OperationReportWorkflow
from workflows.customer_support_report_workflow import CustomerSupportReportWorkflow

dotenv_path = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path)

TEMPORAL_ADDRESS = os.getenv("TEMPORAL_ADDRESS")
if not TEMPORAL_ADDRESS:
    raise ValueError(
        "❌ TEMPORAL_ADDRESS is not set. Please check your .env file at: "
        f"{dotenv_path}"
    )
else:
    print(f"✅ TEMPORAL_ADDRESS loaded: {TEMPORAL_ADDRESS}")


async def main():
    client = await Client.connect(TEMPORAL_ADDRESS)
    report_task_queue = os.getenv("REPORT_TASK_QUEUE", "report-task-queue")

    await asyncio.gather(
        # Existing scheduled workflows
        # client.start_workflow(
        #     PowerTransactionWorkflow.run,
        #     id="power-token-check-workflow",
        #     task_queue="main-task-queue",
        #     cron_schedule="*/30 * * * *",
        #     id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        # ),
        # client.start_workflow(
        #     WalletReversalSlackWorkflow.run,
        #     id="wallet-slack-reversal-workflow",
        #     task_queue="main-task-queue",
        #     cron_schedule="*/30 * * * *",
        #     id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        # ),
        # client.start_workflow(
        #     ProviderBalanceAlertWorkflow.run,
        #     id="provider-balance-alert-workflow",
        #     task_queue="main-task-queue",
        #     cron_schedule="*/10 * * * *",
        # ),
        # client.start_workflow(
        #     ACMEWalletBalanceWorkflow.run,
        #     id="acme-wallet-balance-workflow",
        #     task_queue="main-task-queue",
        #     cron_schedule="*/10 * * * *",
        #     id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        # ),
        # client.start_workflow(
        #     LegacyTransactionSummarySlackAlertWorkflow.run,
        #     id="legacy-transaction-summary-alert-workflow",
        #     task_queue="main-task-queue",
        #     cron_schedule="*/30 * * * *",
        #     id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        # ),

        # ETL: DAILY MONGO → GCS → BQ STAGING → PROD SNAPSHOT

        client.start_workflow(
            MongoExportWorkflow.run,
            id="mongo-export-daily-workflow",
            task_queue="etl-task-queue",
            cron_schedule="0 1 * * *",  # 01:00 daily
            id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        ),
        client.start_workflow(
            BqLoadWorkflow.run,
            id="mongo-bq-load-daily-workflow",
            task_queue="etl-task-queue",
            cron_schedule="0 2 * * *",  # 02:00 daily
            id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        ),
        client.start_workflow(
            MongoFullSnapshotWorkflow.run,
            args=[None],
            id="mongo-full-snapshot-daily-workflow",
            task_queue="etl-task-queue",
            cron_schedule="0 3 * * *",  # 03:00 daily
            id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        ),
        client.start_workflow(
            MongoIncrementalSnapshotWorkflow.run,
            args=[None],
            id="mongo-incremental-snapshot-daily-workflow",
            task_queue="etl-task-queue",
            cron_schedule="0 6 * * *",  # 06:00 daily
            id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        ),
        client.start_workflow(
            ReportGenerationWorkflow.run,
            id="weekly-report-generation-workflow",
            task_queue=report_task_queue,
            cron_schedule="0 2 * * 1",  # 02:00 every Monday
            id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        ),
        client.start_workflow(
            OperationReportWorkflow.run,
            id="operations-report-generation-workflow",
            task_queue=report_task_queue,
            cron_schedule="30 2 * * 1",  # 02:30 every Monday
            id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        ),
        client.start_workflow(
            CustomerSupportReportWorkflow.run,
            id="customer-support-report-generation-workflow",
            task_queue=report_task_queue,
            cron_schedule="0 3 * * 1",  # 03:00 every Monday
            id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
        ),
    )

    print("✅ All workflows scheduled.")


if __name__ == "__main__":
    asyncio.run(main())
