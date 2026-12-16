import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy

from workflows.report_generation_workflow import ReportGenerationWorkflow
from workflows.operation_report_workflow import OperationReportWorkflow


dotenv_path = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path)


async def main() -> None:
    temporal_address = os.getenv("TEMPORAL_ADDRESS", "localhost:7233").strip() or "localhost:7233"

    task_queue = os.getenv("REPORT_TASK_QUEUE", "report-task-queue").strip() or "report-task-queue"

    client = await Client.connect(temporal_address)

    growth_handle = await client.start_workflow(
        ReportGenerationWorkflow.run,
        id="report-generation-workflow",
        task_queue=task_queue,
        id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
    )
    print(f"Started growth workflow: {growth_handle.id} (run_id={growth_handle.run_id})")

    operation_handle = await client.start_workflow(
        OperationReportWorkflow.run,
        id="operation-report-workflow",
        task_queue=task_queue,
        id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
    )
    print(f"Started operations workflow: {operation_handle.id} (run_id={operation_handle.run_id})")

    growth_result, operation_result = await asyncio.gather(
        growth_handle.result(),
        operation_handle.result(),
    )
    print(f"Growth report generated: {growth_result}")
    print(f"Operations report generated: {operation_result}")


if __name__ == "__main__":
    asyncio.run(main())
