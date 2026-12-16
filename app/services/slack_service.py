"""Slack service for user management and notifications"""

import logging
from typing import Optional
import aiohttp
from app.config.settings import SlackConfig
from app.models.payloads import SlackUserResult

logger = logging.getLogger(__name__)


class SlackService:
    """Slack API client for user management and notifications"""

    def __init__(self, config: SlackConfig):
        self.config = config
        self.base_url = "https://slack.com/api"
        self.headers = {
            "Authorization": f"Bearer {config.token}",
            "Content-Type": "application/json",
        }

    async def invite_user(self, email: str) -> SlackUserResult:
        """
        Invite user to Slack workspace
        
        Args:
            email: User email address
            
        Returns:
            SlackUserResult with success status and user_id if successful
        """
        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    "email": email,
                    "channels": [],
                    "ultra_restricted": False,
                    "restricted": False,
                }
                
                async with session.post(
                    f"{self.base_url}/users.admin.invite",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()
                    
                    if data.get("ok"):
                        logger.info(f"Successfully invited {email} to Slack")
                        return SlackUserResult(
                            success=True,
                            user_id=data.get("user_id"),
                            message=f"User {email} invited to Slack",
                        )
                    else:
                        error_msg = data.get("error", "Unknown error")
                        logger.error(f"Failed to invite {email}: {error_msg}")
                        return SlackUserResult(
                            success=False,
                            error=error_msg,
                        )
        except Exception as e:
            logger.error(f"Slack invite error for {email}: {str(e)}")
            return SlackUserResult(
                success=False,
                error=str(e),
            )

    async def deactivate_user(self, email: str) -> SlackUserResult:
        """
        Deactivate Slack user account
        
        Args:
            email: User email address
            
        Returns:
            SlackUserResult with success status
        """
        try:
            # First, get user ID from email
            user_id = await self._get_user_id_by_email(email)
            if not user_id:
                return SlackUserResult(
                    success=False,
                    error=f"User with email {email} not found",
                )
            
            async with aiohttp.ClientSession() as session:
                payload = {"user": user_id}
                
                async with session.post(
                    f"{self.base_url}/users.admin.setInactive",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()
                    
                    if data.get("ok"):
                        logger.info(f"Successfully deactivated Slack user {email}")
                        return SlackUserResult(
                            success=True,
                            user_id=user_id,
                            message=f"User {email} deactivated",
                        )
                    else:
                        error_msg = data.get("error", "Unknown error")
                        logger.error(f"Failed to deactivate {email}: {error_msg}")
                        return SlackUserResult(
                            success=False,
                            error=error_msg,
                        )
        except Exception as e:
            logger.error(f"Slack deactivate error for {email}: {str(e)}")
            return SlackUserResult(
                success=False,
                error=str(e),
            )

    async def post_message(self, channel: str, message: str) -> bool:
        """
        Post message to Slack channel
        
        Args:
            channel: Channel ID or name
            message: Message text (markdown supported)
            
        Returns:
            True if successful, False otherwise
        """
        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    "channel": channel,
                    "text": message,
                    "mrkdwn": True,
                }
                
                async with session.post(
                    f"{self.base_url}/chat.postMessage",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()
                    
                    if data.get("ok"):
                        logger.info(f"Posted message to {channel}")
                        return True
                    else:
                        logger.error(f"Failed to post message: {data.get('error')}")
                        return False
        except Exception as e:
            logger.error(f"Slack post message error: {str(e)}")
            return False

    async def _get_user_id_by_email(self, email: str) -> Optional[str]:
        """
        Get Slack user ID by email
        
        Args:
            email: User email address
            
        Returns:
            User ID if found, None otherwise
        """
        try:
            async with aiohttp.ClientSession() as session:
                params = {"email": email}
                
                async with session.get(
                    f"{self.base_url}/users.lookupByEmail",
                    params=params,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()
                    
                    if data.get("ok"):
                        return data.get("user", {}).get("id")
                    else:
                        logger.warning(f"User not found for email {email}")
                        return None
        except Exception as e:
            logger.error(f"Error looking up user {email}: {str(e)}")
            return None
