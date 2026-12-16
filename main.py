import asyncio
import logging
import os
from dotenv import load_dotenv
from temporalio.client import Client

from worker import create_worker
from scheduler import bootstrap_schedules

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("main")

# Load .env
load_dotenv()


def _require_env(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise RuntimeError(f"{name} is not set")
    return val


async def main():
    temporal_address = _require_env("TEMPORAL_ADDRESS")
    task_queue = os.getenv("TEMPORAL_TASK_QUEUE", "main-task-queue")

    logger.info(
        "Connecting to Temporal at %s (task queue: %s)",
        temporal_address,
        task_queue,
    )

    # Connect to Temporal
    client = await Client.connect(temporal_address)

    # ------------------------------------------------
    # Schedule bootstrap (run once if enabled)
    # ------------------------------------------------
    if os.getenv("ENABLE_SCHEDULE_BOOTSTRAP", "false").lower() == "true":
        logger.info("📅 Schedule bootstrap enabled. Bootstrapping schedules...")
        await bootstrap_schedules(client)
    else:
        logger.info("📅 Schedule bootstrap disabled. Skipping schedule creation.")

    # Create and start worker
    worker = create_worker(client, task_queue)

    logger.info("🚀 Worker running")
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())