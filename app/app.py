"""FastAPI application setup for Employee Lifecycle Automation"""

import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from temporalio.client import Client

from app.config.settings import get_config
from app.api.clickup_webhook import setup_webhook_handler
from app.workers.lifecycle_worker import create_lifecycle_worker

logger = logging.getLogger(__name__)


def create_app(temporal_client: Client) -> FastAPI:
    """
    Create and configure FastAPI application
    
    Args:
        temporal_client: Connected Temporal client instance
        
    Returns:
        Configured FastAPI app
    """
    app = FastAPI(
        title="Employee Lifecycle Automation",
        description="Automates employee onboarding and offboarding via Temporal workflows",
        version="1.0.0",
    )

    # Add CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Health check endpoint
    @app.get("/health")
    async def health_check():
        """Health check endpoint"""
        return {"status": "healthy", "service": "lifecycle-automation"}

    # Setup webhook handler
    setup_webhook_handler(app, temporal_client)

    logger.info("FastAPI application created and configured")
    return app


async def start_app(app: FastAPI, temporal_client: Client):
    """
    Start application and worker
    
    Args:
        app: FastAPI application
        temporal_client: Temporal client instance
    """
    config = get_config()
    
    logger.info(f"Starting Employee Lifecycle Automation")
    logger.info(f"Temporal: {config.temporal.address}")
    logger.info(f"Task Queue: {config.temporal.task_queue}")
    
    # Create and start worker
    worker = create_lifecycle_worker(temporal_client, config.temporal.task_queue)
    
    # Run worker in background
    import asyncio
    asyncio.create_task(worker.run())
    
    logger.info("Lifecycle worker started")
