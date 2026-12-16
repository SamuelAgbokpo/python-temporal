"""ClickUp service for task management"""

import logging
import json
import aiohttp
from typing import Dict, Any
from app.config.settings import ClickUpConfig
from app.models.payloads import ClickUpUpdateResult

logger = logging.getLogger(__name__)


class ClickUpService:
    """ClickUp API client for task management"""

    def __init__(self, config: ClickUpConfig):
        self.config = config
        self.base_url = "https://api.clickup.com/api/v2"
        self.headers = {
            "Authorization": config.token,
            "Content-Type": "application/json",
        }

    async def add_comment(self, task_id: str, comment_text: str) -> ClickUpUpdateResult:
        """
        Add comment to ClickUp task
        
        Args:
            task_id: ClickUp task ID
            comment_text: Comment text (markdown supported)
            
        Returns:
            ClickUpUpdateResult with success status
        """
        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    "comment_text": comment_text,
                }

                async with session.post(
                    f"{self.base_url}/task/{task_id}/comment",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status == 200:
                        logger.info(f"Added comment to ClickUp task {task_id}")
                        return ClickUpUpdateResult(
                            success=True,
                            task_id=task_id,
                            message="Comment added",
                        )
                    else:
                        error_text = await resp.text()
                        logger.error(f"Failed to add comment to {task_id}: {error_text}")
                        return ClickUpUpdateResult(
                            success=False,
                            task_id=task_id,
                            error=error_text,
                        )
        except Exception as e:
            logger.error(f"ClickUp add comment error for {task_id}: {str(e)}")
            return ClickUpUpdateResult(
                success=False,
                task_id=task_id,
                error=str(e),
            )

    async def update_checklist(
        self, task_id: str, checklist_updates: Dict[str, Any]
    ) -> ClickUpUpdateResult:
        """
        Update checklist items in ClickUp task
        
        Args:
            task_id: ClickUp task ID
            checklist_updates: Dictionary of checklist item updates
                               Format: {item_name: {resolved: True/False}}
            
        Returns:
            ClickUpUpdateResult with success status
        """
        try:
            # First, get task to retrieve checklist info
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self.base_url}/task/{task_id}",
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    task_data = await resp.json()

                    if resp.status != 200:
                        return ClickUpUpdateResult(
                            success=False,
                            task_id=task_id,
                            error="Failed to fetch task",
                        )

                    checklists = task_data.get("checklists", [])
                    if not checklists:
                        return ClickUpUpdateResult(
                            success=False,
                            task_id=task_id,
                            error="No checklists found",
                        )

                    checklist_id = checklists[0]["id"]
                    items = checklists[0].get("items", [])

                    # Update checklist items
                    for item in items:
                        item_name = item.get("name")
                        if item_name in checklist_updates:
                            item_id = item.get("id")
                            update_data = checklist_updates[item_name]
                            
                            async with session.put(
                                f"{self.base_url}/checklist/{checklist_id}/item/{item_id}",
                                json=update_data,
                                headers=self.headers,
                                timeout=aiohttp.ClientTimeout(total=30),
                            ) as update_resp:
                                if update_resp.status != 200:
                                    logger.warning(f"Failed to update checklist item {item_name}")

                logger.info(f"Updated checklist items for task {task_id}")
                return ClickUpUpdateResult(
                    success=True,
                    task_id=task_id,
                    message="Checklist updated",
                )
        except Exception as e:
            logger.error(f"ClickUp update checklist error for {task_id}: {str(e)}")
            return ClickUpUpdateResult(
                success=False,
                task_id=task_id,
                error=str(e),
            )

    async def update_task_status(self, task_id: str, status: str) -> ClickUpUpdateResult:
        """
        Update ClickUp task status
        
        Args:
            task_id: ClickUp task ID
            status: New status (e.g., "completed", "in progress")
            
        Returns:
            ClickUpUpdateResult with success status
        """
        try:
            async with aiohttp.ClientSession() as session:
                payload = {"status": status}

                async with session.put(
                    f"{self.base_url}/task/{task_id}",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status == 200:
                        logger.info(f"Updated task {task_id} status to {status}")
                        return ClickUpUpdateResult(
                            success=True,
                            task_id=task_id,
                            message=f"Status updated to {status}",
                        )
                    else:
                        error_text = await resp.text()
                        logger.error(f"Failed to update task {task_id} status: {error_text}")
                        return ClickUpUpdateResult(
                            success=False,
                            task_id=task_id,
                            error=error_text,
                        )
        except Exception as e:
            logger.error(f"ClickUp update status error for {task_id}: {str(e)}")
            return ClickUpUpdateResult(
                success=False,
                task_id=task_id,
                error=str(e),
            )
