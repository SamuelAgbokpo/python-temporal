import asyncio
import os
from pathlib import Path
from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy

from workflows.app_reviews_workflow import AppReviewsWorkflow

dotenv_path = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path)


async def main() -> None:
    temporal_address = os.getenv("TEMPORAL_ADDRESS", "localhost:7233").strip() or "localhost:7233"
    task_queue = os.getenv("TEMPORAL_TASK_QUEUE", "main-task-queue").strip() or "main-task-queue"
    
    print(f"Connecting to Temporal at {temporal_address}...")
    client = await Client.connect(temporal_address)
    
    print("Starting AppReviewsWorkflow...")
    handle = await client.start_workflow(
        AppReviewsWorkflow.run,
        id="app-reviews-manual-run",
        task_queue=task_queue,
        id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,
    )
    print(f"✅ AppReviewsWorkflow started successfully!")
    print(f"Workflow ID: {handle.id}")
    print(f"Run ID: {handle.run_id}")
    
    print("Waiting for workflow to complete...")
    result = await handle.result()
    print("\n🎉 App reviews workflow completed successfully!")
    print("Result summary:")
    for key, value in result.items():
        print(f"  - {key}: {value}")


if __name__ == "__main__":
    asyncio.run(main())
