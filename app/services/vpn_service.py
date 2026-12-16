"""VPN service for account management"""

import logging
import aiohttp
from app.config.settings import VPNConfig
from app.models.payloads import VPNAccountResult

logger = logging.getLogger(__name__)


class VPNService:
    """VPN abstraction service for account management"""

    def __init__(self, config: VPNConfig):
        self.config = config
        self.base_url = config.api_url.rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
        }

    async def create_account(self, email: str, employee_name: str = "") -> VPNAccountResult:
        """
        Create VPN account for employee
        
        Args:
            email: Employee email
            employee_name: Employee display name
            
        Returns:
            VPNAccountResult with success status
        """
        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    "email": email,
                    "username": email.split("@")[0],  # Use email prefix as username
                    "name": employee_name or email.split("@")[0],
                    "provider": self.config.provider,
                    "active": True,
                }

                async with session.post(
                    f"{self.base_url}/accounts",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()

                    if resp.status in (200, 201):
                        logger.info(f"Successfully created VPN account for {email}")
                        return VPNAccountResult(
                            success=True,
                            account_id=data.get("id"),
                            message=f"VPN account created for {email}",
                        )
                    else:
                        error_msg = data.get("error", "Unknown error")
                        logger.error(f"Failed to create VPN account for {email}: {error_msg}")
                        return VPNAccountResult(
                            success=False,
                            error=error_msg,
                        )
        except Exception as e:
            logger.error(f"VPN create account error for {email}: {str(e)}")
            return VPNAccountResult(
                success=False,
                error=str(e),
            )

    async def disable_account(self, email: str) -> VPNAccountResult:
        """
        Disable VPN account (offboarding)
        
        Args:
            email: Employee email
            
        Returns:
            VPNAccountResult with success status
        """
        try:
            # Get account ID first
            account_id = await self._get_account_id(email)
            if not account_id:
                return VPNAccountResult(
                    success=False,
                    error=f"VPN account not found for {email}",
                )

            async with aiohttp.ClientSession() as session:
                payload = {"active": False}

                async with session.patch(
                    f"{self.base_url}/accounts/{account_id}",
                    json=payload,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()

                    if resp.status == 200:
                        logger.info(f"Successfully disabled VPN account for {email}")
                        return VPNAccountResult(
                            success=True,
                            account_id=account_id,
                            message=f"VPN account disabled for {email}",
                        )
                    else:
                        error_msg = data.get("error", "Unknown error")
                        logger.error(f"Failed to disable VPN account for {email}: {error_msg}")
                        return VPNAccountResult(
                            success=False,
                            error=error_msg,
                        )
        except Exception as e:
            logger.error(f"VPN disable account error for {email}: {str(e)}")
            return VPNAccountResult(
                success=False,
                error=str(e),
            )

    async def _get_account_id(self, email: str) -> str:
        """
        Get VPN account ID by email
        
        Args:
            email: Employee email
            
        Returns:
            Account ID if found, empty string otherwise
        """
        try:
            async with aiohttp.ClientSession() as session:
                params = {"email": email}

                async with session.get(
                    f"{self.base_url}/accounts",
                    params=params,
                    headers=self.headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    data = await resp.json()

                    if resp.status == 200:
                        accounts = data.get("accounts", [])
                        if accounts:
                            return accounts[0].get("id", "")
                    
                    logger.warning(f"VPN account not found for {email}")
                    return ""
        except Exception as e:
            logger.error(f"Error looking up VPN account for {email}: {str(e)}")
            return ""
