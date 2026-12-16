"""Main entry point for Employee Lifecycle Automation service"""

import asyncio
import logging
import os
from dotenv import load_dotenv
from temporalio.client import Client
from fastapi import FastAPI
import uvicorn

from app.config.settings import get_config
from app.app import create_app, start_app
from app.workers.lifecycle_worker import create_lifecycle_worker

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


async def main():
    """Main entry point"""
    config = get_config()
    
    try:
        # Connect to Temporal
        logger.info(f"Connecting to Temporal at {config.temporal.address}")
        temporal_client = await Client.connect(config.temporal.address)
        logger.info("Connected to Temporal")
        
        # Create FastAPI app
        app = create_app(temporal_client)
        
        # Create worker
        worker = create_lifecycle_worker(temporal_client, config.temporal.task_queue)
        
        # Start worker in background task
        async def run_worker():
            logger.info("Starting Temporal worker")
            await worker.run()
        
        # Run Uvicorn server with worker
        config_dict = {
            "app": app,
            "host": os.getenv("API_HOST", "0.0.0.0"),
            "port": int(os.getenv("API_PORT", 8000)),
            "log_level": config.log_level.lower(),
        }
        
        server = uvicorn.Server(uvicorn.Config(**config_dict))
        
        # Run server and worker concurrently
        await asyncio.gather(
            server.serve(),
            run_worker(),
        )
        
    except Exception as e:
        logger.error(f"Application error: {str(e)}", exc_info=True)
        raise


if __name__ == "__main__":
    asyncio.run(main())
