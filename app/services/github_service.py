"""GitHub service for user and team management"""

import logging
from typing import Optional, List
import aiohttp
from app.config.settings import GitHubConfig
from app.models.payloads import GitHubResult

logger = logging.getLogger(__name__)


class GitHubService:
    """GitHub API client for org and team management"""

    def __init__(self, config: GitHubConfig):
        self.config = config
        self.base_url = "https://api.github.com"
        self.headers = {
            "Authorization": f"token {config.token}",
            "Accept": "application/vnd.github.v3+json",
            "Content-Type": "application/json",
        }

    async def add_user_to_org(self, username: str) -> GitHubResult:
        """
        Invite user to GitHub organization
        
        Args:
            username: GitHub username
            
        Returns:
            GitHubResult with success status
        """
        try:
            async with aiohttp.ClientSession() as session:
                payload = {"role": "member"}
                
                async with session.put(
                    f"{self.base_url}/orgs/{self.config.org}/members/{username}",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status in (201, 204):
                        logger.info(f"Successfully added {username} to org {self.config.org}")
                        return GitHubResult(
                            success=True,
                            username=username,
                            message=f"User {username} added to organization",
                        )
                    else:
                        error_text = await resp.text()
                        logger.error(f"Failed to add {username}: {error_text}")
                        return GitHubResult(
                            success=False,
                            error=error_text,
                        )
        except Exception as e:
            logger.error(f"GitHub add user error for {username}: {str(e)}")
            return GitHubResult(
                success=False,
                error=str(e),
            )

    async def remove_user_from_org(self, username: str) -> GitHubResult:
        """
        Remove user from GitHub organization
        
        Args:
            username: GitHub username
            
        Returns:
            GitHubResult with success status
        """
        try:
            async with aiohttp.ClientSession() as session:
                async with session.delete(
                    f"{self.base_url}/orgs/{self.config.org}/members/{username}",
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status in (204, 404):  # 404 means already removed
                        logger.info(f"Successfully removed {username} from org {self.config.org}")
                        return GitHubResult(
                            success=True,
                            username=username,
                            message=f"User {username} removed from organization",
                        )
                    else:
                        error_text = await resp.text()
                        logger.error(f"Failed to remove {username}: {error_text}")
                        return GitHubResult(
                            success=False,
                            error=error_text,
                        )
        except Exception as e:
            logger.error(f"GitHub remove user error for {username}: {str(e)}")
            return GitHubResult(
                success=False,
                error=str(e),
            )

    async def add_user_to_team(self, team_slug: str, username: str) -> GitHubResult:
        """
        Add user to GitHub team
        
        Args:
            team_slug: Team slug (lowercase name)
            username: GitHub username
            
        Returns:
            GitHubResult with success status
        """
        try:
            async with aiohttp.ClientSession() as session:
                payload = {"role": "member"}
                
                async with session.put(
                    f"{self.base_url}/orgs/{self.config.org}/teams/{team_slug}/memberships/{username}",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status in (200, 201):
                        logger.info(f"Successfully added {username} to team {team_slug}")
                        return GitHubResult(
                            success=True,
                            username=username,
                            message=f"User {username} added to team {team_slug}",
                        )
                    else:
                        error_text = await resp.text()
                        logger.error(f"Failed to add {username} to team {team_slug}: {error_text}")
                        return GitHubResult(
                            success=False,
                            error=error_text,
                        )
        except Exception as e:
            logger.error(f"GitHub add to team error for {username}: {str(e)}")
            return GitHubResult(
                success=False,
                error=str(e),
            )

    async def remove_user_from_team(self, team_slug: str, username: str) -> GitHubResult:
        """
        Remove user from GitHub team
        
        Args:
            team_slug: Team slug (lowercase name)
            username: GitHub username
            
        Returns:
            GitHubResult with success status
        """
        try:
            async with aiohttp.ClientSession() as session:
                async with session.delete(
                    f"{self.base_url}/orgs/{self.config.org}/teams/{team_slug}/memberships/{username}",
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status in (204, 404):  # 404 means already removed
                        logger.info(f"Successfully removed {username} from team {team_slug}")
                        return GitHubResult(
                            success=True,
                            username=username,
                            message=f"User {username} removed from team {team_slug}",
                        )
                    else:
                        error_text = await resp.text()
                        logger.error(f"Failed to remove {username} from team {team_slug}: {error_text}")
                        return GitHubResult(
                            success=False,
                            error=error_text,
                        )
        except Exception as e:
            logger.error(f"GitHub remove from team error for {username}: {str(e)}")
            return GitHubResult(
                success=False,
                error=str(e),
            )

    async def assign_teams(
        self, username: str, backend: bool = False, frontend: bool = False, devops: bool = False
    ) -> GitHubResult:
        """
        Assign user to relevant teams based on role
        
        Args:
            username: GitHub username
            backend: Add to backend team
            frontend: Add to frontend team
            devops: Add to devops team
            
        Returns:
            GitHubResult with combined status
        """
        teams_to_add = []
        if backend:
            teams_to_add.append("accelerate-backend")
        if frontend:
            teams_to_add.append("accelerate-frontend")
        if devops:
            teams_to_add.extend(["platform", "devops"])

        errors = []
        for team_slug in teams_to_add:
            result = await self.add_user_to_team(team_slug, username)
            if not result.success:
                errors.append(f"{team_slug}: {result.error}")

        if errors:
            return GitHubResult(
                success=False,
                username=username,
                error="; ".join(errors),
            )

        return GitHubResult(
            success=True,
            username=username,
            message=f"User {username} assigned to {len(teams_to_add)} teams",
        )

    async def remove_teams(self, username: str) -> GitHubResult:
        """
        Remove user from all teams (for offboarding)
        
        Args:
            username: GitHub username
            
        Returns:
            GitHubResult with combined status
        """
        try:
            # Get all teams user is member of
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self.base_url}/orgs/{self.config.org}/members/{username}/teams",
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status == 200:
                        teams = await resp.json()
                        team_slugs = [t["slug"] for t in teams]
                    else:
                        logger.warning(f"Could not list teams for {username}")
                        team_slugs = []

            # Remove from each team
            errors = []
            for team_slug in team_slugs:
                result = await self.remove_user_from_team(team_slug, username)
                if not result.success:
                    errors.append(f"{team_slug}: {result.error}")

            if errors:
                return GitHubResult(
                    success=False,
                    username=username,
                    error="; ".join(errors),
                )

            return GitHubResult(
                success=True,
                username=username,
                message=f"User {username} removed from all teams",
            )
        except Exception as e:
            logger.error(f"GitHub remove teams error for {username}: {str(e)}")
            return GitHubResult(
                success=False,
                error=str(e),
            )
