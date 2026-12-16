import httpx
from temporalio.exceptions import ApplicationError
from customer_support_roaster.config import ROSTER_API_URL, ROSTER_API_KEY

async def send_roster_to_backend(payload):
    if not ROSTER_API_KEY:
        raise ApplicationError("Roster API key missing", non_retryable=True)
    async with httpx.AsyncClient(timeout=60, follow_redirects=False) as client:
        try:
            response = await client.post(ROSTER_API_URL, json=payload, headers={'X-Roster-API-Key':ROSTER_API_KEY})
        except httpx.RequestError:
            raise ApplicationError('Roster API network failure') from None
        status = response.status_code
        if not 200 <= status < 300:
            raise ApplicationError(f'Roster API HTTP {status}', non_retryable=status < 500 and status not in (408,429))
