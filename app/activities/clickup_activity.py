"""ClickUp activities for Temporal workflows"""

import logging
from typing import Dict, Any, List
from temporalio import activity
from app.config.settings import ClickUpConfig
from app.services.clickup_service import ClickUpService
from app.models.payloads import ClickUpUpdateResult

logger = logging.getLogger(__name__)


@activity.defn
async def clickup_add_comment(
    task_id: str, comment_text: str, config: ClickUpConfig
) -> ClickUpUpdateResult:
    """
    Activity: Add comment to ClickUp task
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Adding duplicate comments is tolerable
    
    Args:
        task_id: ClickUp task ID
        comment_text: Comment text
        config: ClickUp configuration
        
    Returns:
        ClickUpUpdateResult with success status
    """
    logger.info(f"[Activity] clickup_add_comment: {task_id}")
    service = ClickUpService(config)
    result = await service.add_comment(task_id, comment_text)
    logger.info(f"[Activity] clickup_add_comment result: {result.success}")
    return result


@activity.defn
async def clickup_update_checklist(
    task_id: str, checklist_updates: Dict[str, Any], config: ClickUpConfig
) -> ClickUpUpdateResult:
    """
    Activity: Update checklist items in ClickUp task
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Updating already-updated items is safe
    
    Args:
        task_id: ClickUp task ID
        checklist_updates: Dictionary of checklist updates
        config: ClickUp configuration
        
    Returns:
        ClickUpUpdateResult with success status
    """
    logger.info(f"[Activity] clickup_update_checklist: {task_id}")
    service = ClickUpService(config)
    result = await service.update_checklist(task_id, checklist_updates)
    logger.info(f"[Activity] clickup_update_checklist result: {result.success}")
    return result


@activity.defn
async def clickup_update_status(
    task_id: str, status: str, config: ClickUpConfig
) -> ClickUpUpdateResult:
    """
    Activity: Update ClickUp task status
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Setting to same status is safe
    
    Args:
        task_id: ClickUp task ID
        status: New task status
        config: ClickUp configuration
        
    Returns:
        ClickUpUpdateResult with success status
    """
    logger.info(f"[Activity] clickup_update_status: {task_id} -> {status}")
    service = ClickUpService(config)
    result = await service.update_task_status(task_id, status)
    logger.info(f"[Activity] clickup_update_status result: {result.success}")
    return result
