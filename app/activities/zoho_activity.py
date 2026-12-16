"""Zoho activities for Temporal workflows"""

import logging
from temporalio import activity
from app.config.settings import ZohoConfig
from app.services.zoho_service import ZohoService
from app.models.payloads import ZohoMailboxResult

logger = logging.getLogger(__name__)


@activity.defn
async def create_zoho_mailbox(
    employee_name: str, work_email: str, config: ZohoConfig
) -> ZohoMailboxResult:
    """
    Activity: Create Zoho mailbox for employee
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Creating duplicate mailbox returns existing mailbox
    
    Args:
        employee_name: Employee full name
        work_email: Employee work email
        config: Zoho configuration
        
    Returns:
        ZohoMailboxResult with success status and mailbox ID
    """
    logger.info(f"[Activity] create_zoho_mailbox: {work_email}")
    service = ZohoService(config)
    result = await service.create_mailbox(work_email, employee_name)
    logger.info(f"[Activity] create_zoho_mailbox result: {result.success}")
    return result


@activity.defn
async def disable_zoho_mailbox(work_email: str, config: ZohoConfig) -> ZohoMailboxResult:
    """
    Activity: Disable Zoho mailbox (suspend login, preserve mailbox)
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Suspending already-suspended mailbox is safe
    
    Args:
        work_email: Employee work email
        config: Zoho configuration
        
    Returns:
        ZohoMailboxResult with success status
    """
    logger.info(f"[Activity] disable_zoho_mailbox: {work_email}")
    service = ZohoService(config)
    result = await service.disable_mailbox(work_email)
    logger.info(f"[Activity] disable_zoho_mailbox result: {result.success}")
    return result
