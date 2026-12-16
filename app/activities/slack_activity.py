"""Slack activities for Temporal workflows"""

import logging
from temporalio import activity
from app.config.settings import SlackConfig
from app.services.slack_service import SlackService
from app.models.payloads import SlackUserResult

logger = logging.getLogger(__name__)


@activity.defn
async def invite_slack_user(work_email: str, config: SlackConfig) -> SlackUserResult:
    """
    Activity: Invite user to Slack workspace
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Slack API handles duplicate invites gracefully
    
    Args:
        work_email: Employee work email
        config: Slack configuration
        
    Returns:
        SlackUserResult with success status and user ID if successful
    """
    logger.info(f"[Activity] invite_slack_user: {work_email}")
    service = SlackService(config)
    result = await service.invite_user(work_email)
    logger.info(f"[Activity] invite_slack_user result: {result.success}")
    return result


@activity.defn
async def deactivate_slack_user(work_email: str, config: SlackConfig) -> SlackUserResult:
    """
    Activity: Deactivate Slack user account
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Deactivating already-inactive user is safe
    
    Args:
        work_email: Employee work email
        config: Slack configuration
        
    Returns:
        SlackUserResult with success status
    """
    logger.info(f"[Activity] deactivate_slack_user: {work_email}")
    service = SlackService(config)
    result = await service.deactivate_user(work_email)
    logger.info(f"[Activity] deactivate_slack_user result: {result.success}")
    return result


@activity.defn
async def post_onboarding_report(
    channel: str,
    employee_name: str,
    work_email: str,
    github_username: str,
    teams: list,
    role: str,
    config: SlackConfig,
) -> bool:
    """
    Activity: Post onboarding summary to Slack
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Posting duplicate messages is tolerable
    
    Args:
        channel: Slack channel
        employee_name: Employee name
        work_email: Employee email
        github_username: GitHub username
        teams: List of assigned teams
        role: Employee role
        config: Slack configuration
        
    Returns:
        True if successful, False otherwise
    """
    logger.info(f"[Activity] post_onboarding_report: {employee_name}")
    
    teams_str = ", ".join(teams) if teams else "None"
    message = f"""
✅ *ONBOARDING COMPLETE*

*Employee:* {employee_name}
*Email:* {work_email}
*Role:* {role}
*GitHub:* {github_username or "N/A"}
*Teams:* {teams_str}

*Created:*
✓ Slack account
✓ Zoho mailbox
✓ GitHub access
✓ VPN account
"""
    
    service = SlackService(config)
    result = await service.post_message(channel, message)
    logger.info(f"[Activity] post_onboarding_report result: {result}")
    return result


@activity.defn
async def post_offboarding_report(
    channel: str,
    employee_name: str,
    work_email: str,
    github_username: str,
    failures: list,
    config: SlackConfig,
) -> bool:
    """
    Activity: Post offboarding summary to Slack
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Posting duplicate messages is tolerable
    
    Args:
        channel: Slack channel
        employee_name: Employee name
        work_email: Employee email
        github_username: GitHub username
        failures: List of any failures
        config: Slack configuration
        
    Returns:
        True if successful, False otherwise
    """
    logger.info(f"[Activity] post_offboarding_report: {employee_name}")
    
    failures_str = ""
    if failures:
        failures_str = "\n*Issues:*\n" + "\n".join([f"⚠️ {f}" for f in failures])
    
    message = f"""
✅ *OFFBOARDING COMPLETE*

*Employee:* {employee_name}
*Email:* {work_email}
*GitHub:* {github_username or "N/A"}

*Completed:*
✓ Slack deactivated
✓ GitHub removed
✓ Zoho mailbox suspended
✓ VPN account disabled
{failures_str}
"""
    
    service = SlackService(config)
    result = await service.post_message(channel, message)
    logger.info(f"[Activity] post_offboarding_report result: {result}")
    return result
