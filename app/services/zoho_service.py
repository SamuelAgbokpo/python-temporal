"""Zoho service for mailbox management"""

import logging
import aiohttp
import time
from app.config.settings import ZohoConfig
from app.models.payloads import ZohoMailboxResult

logger = logging.getLogger(__name__)


class ZohoService:
    """Zoho Admin API client for mailbox management"""

    def __init__(self, config: ZohoConfig):
        self.config = config
        self.base_url = f"https://admin.zoho.{config.domain}/api/accounts/{config.org_id}"
        self.access_token: str = ""
        self.token_expiry: float = 0

    async def _get_access_token(self) -> str:
        """
        Get Zoho OAuth access token
        
        Returns:
            Access token string
        """
        # Return cached token if valid
        if self.access_token and time.time() < self.token_expiry:
            return self.access_token

        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    "client_id": self.config.client_id,
                    "client_secret": self.config.client_secret,
                    "refresh_token": self.config.refresh_token,
                    "grant_type": "refresh_token",
                }

                async with session.post(
                    f"https://accounts.zoho.{self.config.domain}/oauth/v2/token",
                    data=payload,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()

                    if "access_token" in data:
                        self.access_token = data["access_token"]
                        # Cache for 3500 seconds (expires in 1 hour, refresh 5 min before)
                        self.token_expiry = time.time() + 3500
                        logger.debug("Zoho access token refreshed")
                        return self.access_token
                    else:
                        raise ValueError(f"Failed to get Zoho token: {data.get('error_description', 'Unknown error')}")
        except Exception as e:
            logger.error(f"Zoho token refresh error: {str(e)}")
            raise

    async def create_mailbox(self, email: str, display_name: str) -> ZohoMailboxResult:
        """
        Create Zoho mailbox for employee
        
        Args:
            email: Email address
            display_name: Display name
            
        Returns:
            ZohoMailboxResult with success status
        """
        try:
            token = await self._get_access_token()
            
            async with aiohttp.ClientSession() as session:
                headers = {
                    "Authorization": f"Zoho-oauthtoken {token}",
                    "Content-Type": "application/json",
                }
                payload = {
                    "firstName": display_name.split()[0] if display_name else "User",
                    "lastName": display_name.split()[-1] if display_name and len(display_name.split()) > 1 else "",
                    "mailboxPlan": "zohomail",  # Adjust based on your Zoho plan
                    "status": "active",
                    "email": email,
                }

                async with session.post(
                    f"{self.base_url}/users",
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()

                    if resp.status == 200 and data.get("statusCode") == 200:
                        user_data = data.get("data", {})
                        logger.info(f"Successfully created Zoho mailbox for {email}")
                        return ZohoMailboxResult(
                            success=True,
                            mailbox_id=user_data.get("zId"),
                            message=f"Mailbox created for {email}",
                        )
                    else:
                        error_msg = data.get("message", "Unknown error")
                        logger.error(f"Failed to create Zoho mailbox for {email}: {error_msg}")
                        return ZohoMailboxResult(
                            success=False,
                            error=error_msg,
                        )
        except Exception as e:
            logger.error(f"Zoho create mailbox error for {email}: {str(e)}")
            return ZohoMailboxResult(
                success=False,
                error=str(e),
            )

    async def disable_mailbox(self, email: str) -> ZohoMailboxResult:
        """
        Disable Zoho mailbox (suspend login, preserve mailbox)
        
        Args:
            email: Email address
            
        Returns:
            ZohoMailboxResult with success status
        """
        try:
            token = await self._get_access_token()
            
            # First, get user ID by email
            user_id = await self._get_user_id_by_email(email, token)
            if not user_id:
                return ZohoMailboxResult(
                    success=False,
                    error=f"User not found for email {email}",
                )

            async with aiohttp.ClientSession() as session:
                headers = {
                    "Authorization": f"Zoho-oauthtoken {token}",
                    "Content-Type": "application/json",
                }
                payload = {
                    "status": "suspended",
                }

                async with session.put(
                    f"{self.base_url}/users/{user_id}",
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()

                    if resp.status == 200 and data.get("statusCode") == 200:
                        logger.info(f"Successfully disabled Zoho mailbox for {email}")
                        return ZohoMailboxResult(
                            success=True,
                            mailbox_id=user_id,
                            message=f"Mailbox suspended for {email}",
                        )
                    else:
                        error_msg = data.get("message", "Unknown error")
                        logger.error(f"Failed to disable Zoho mailbox for {email}: {error_msg}")
                        return ZohoMailboxResult(
                            success=False,
                            error=error_msg,
                        )
        except Exception as e:
            logger.error(f"Zoho disable mailbox error for {email}: {str(e)}")
            return ZohoMailboxResult(
                success=False,
                error=str(e),
            )

    async def _get_user_id_by_email(self, email: str, token: str) -> str:
        """
        Get Zoho user ID by email
        
        Args:
            email: Email address
            token: OAuth access token
            
        Returns:
            User ID if found, empty string otherwise
        """
        try:
            async with aiohttp.ClientSession() as session:
                headers = {
                    "Authorization": f"Zoho-oauthtoken {token}",
                }
                params = {"email": email}

                async with session.get(
                    f"{self.base_url}/users",
                    params=params,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()

                    if resp.status == 200 and data.get("statusCode") == 200:
                        users = data.get("data", [])
                        if users:
                            return users[0].get("zId", "")
                    
                    logger.warning(f"User not found for email {email}")
                    return ""
        except Exception as e:
            logger.error(f"Error looking up Zoho user {email}: {str(e)}")
            return ""
