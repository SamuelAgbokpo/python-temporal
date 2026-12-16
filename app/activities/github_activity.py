"""GitHub activities for Temporal workflows"""

import logging
from temporalio import activity
from app.config.settings import GitHubConfig
from app.services.github_service import GitHubService
from app.models.payloads import GitHubResult

logger = logging.getLogger(__name__)


@activity.defn
async def github_add_user(github_username: str, config: GitHubConfig) -> GitHubResult:
    """
    Activity: Add user to GitHub organization
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Adding existing org member is safe
    
    Args:
        github_username: GitHub username
        config: GitHub configuration
        
    Returns:
        GitHubResult with success status
    """
    logger.info(f"[Activity] github_add_user: {github_username}")
    service = GitHubService(config)
    result = await service.add_user_to_org(github_username)
    logger.info(f"[Activity] github_add_user result: {result.success}")
    return result


@activity.defn
async def github_remove_user(github_username: str, config: GitHubConfig) -> GitHubResult:
    """
    Activity: Remove user from GitHub organization
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Removing non-existent org member is safe
    
    Args:
        github_username: GitHub username
        config: GitHub configuration
        
    Returns:
        GitHubResult with success status
    """
    logger.info(f"[Activity] github_remove_user: {github_username}")
    service = GitHubService(config)
    result = await service.remove_user_from_org(github_username)
    logger.info(f"[Activity] github_remove_user result: {result.success}")
    return result


@activity.defn
async def github_assign_teams(
    github_username: str,
    backend_team: bool = False,
    frontend_team: bool = False,
    devops_team: bool = False,
    config: GitHubConfig = None,
) -> GitHubResult:
    """
    Activity: Assign user to GitHub teams based on role
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Adding to already-assigned team is safe
    
    Args:
        github_username: GitHub username
        backend_team: Assign to backend team
        frontend_team: Assign to frontend team
        devops_team: Assign to devops team
        config: GitHub configuration
        
    Returns:
        GitHubResult with combined status
    """
    logger.info(f"[Activity] github_assign_teams: {github_username}")
    if config is None:
        raise ValueError("GitHub config required")
    
    service = GitHubService(config)
    result = await service.assign_teams(
        github_username,
        backend=backend_team,
        frontend=frontend_team,
        devops=devops_team,
    )
    logger.info(f"[Activity] github_assign_teams result: {result.success}")
    return result


@activity.defn
async def github_remove_teams(github_username: str, config: GitHubConfig) -> GitHubResult:
    """
    Activity: Remove user from all GitHub teams (offboarding)
    
    This activity is replay-safe and idempotent.
    - Replay-safe: Uses only input parameters
    - Idempotent: Removing from already-removed teams is safe
    
    Args:
        github_username: GitHub username
        config: GitHub configuration
        
    Returns:
        GitHubResult with combined status
    """
    logger.info(f"[Activity] github_remove_teams: {github_username}")
    service = GitHubService(config)
    result = await service.remove_teams(github_username)
    logger.info(f"[Activity] github_remove_teams result: {result.success}")
    return result
