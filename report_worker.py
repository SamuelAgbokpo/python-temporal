import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.worker import Worker

from activities.report_generation_activity import generate_reports_ppt_activity
from activities.operation_report_activity import generate_operation_report_activity
from workflows.report_generation_workflow import ReportGenerationWorkflow
from workflows.operation_report_workflow import OperationReportWorkflow


dotenv_path = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path)


async def main() -> None:
    temporal_address = os.getenv("TEMPORAL_ADDRESS", "localhost:7233").strip() or "localhost:7233"
    task_queue = os.getenv("REPORT_TASK_QUEUE", "report-task-queue").strip() or "report-task-queue"

    client = await Client.connect(temporal_address)

    with ThreadPoolExecutor(max_workers=4) as executor:
        worker = Worker(
            client,
            task_queue=task_queue,
            workflows=[ReportGenerationWorkflow, OperationReportWorkflow],
            activities=[generate_reports_ppt_activity, generate_operation_report_activity],
            activity_executor=executor,
        )
        print(f"Report worker listening on '{task_queue}' at {temporal_address}")
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
