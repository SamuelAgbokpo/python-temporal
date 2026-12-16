"""VPN activities for Temporal workflows"""

import logging
from temporalio import activity
from app.config.settings import VPNConfig
from app.services.vpn_service import VPNService
from app.models.payloads import VPNAccountResult

logger = logging.getLogger(__name__)


@activity.defn
async def vpn_create_account(
    work_email: str, employee_name: str, config: VPNConfig
) -> VPNAccountResult:
    """
    Activity: Create VPN account for employee
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Creating duplicate account returns existing account
    
    Args:
        work_email: Employee work email
        employee_name: Employee full name
        config: VPN configuration
        
    Returns:
        VPNAccountResult with success status and account ID
    """
    logger.info(f"[Activity] vpn_create_account: {work_email}")
    service = VPNService(config)
    result = await service.create_account(work_email, employee_name)
    logger.info(f"[Activity] vpn_create_account result: {result.success}")
    return result


@activity.defn
async def vpn_disable_account(work_email: str, config: VPNConfig) -> VPNAccountResult:
    """
    Activity: Disable VPN account (offboarding)
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Disabling already-disabled account is safe
    
    Args:
        work_email: Employee work email
        config: VPN configuration
        
    Returns:
        VPNAccountResult with success status
    """
    logger.info(f"[Activity] vpn_disable_account: {work_email}")
    service = VPNService(config)
    result = await service.disable_account(work_email)
    logger.info(f"[Activity] vpn_disable_account result: {result.success}")
    return result
