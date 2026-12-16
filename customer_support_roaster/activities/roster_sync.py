import asyncio
from temporalio import activity
from temporalio.exceptions import ApplicationError
from customer_support_roaster.config import writes_enabled
from customer_support_roaster.google_sheets import fetch_google_roster
from customer_support_roaster.roster_parser import parse_roster
from customer_support_roaster.roster_client import send_roster_to_backend

@activity.defn
async def synchronize_support_roster(dry_run: bool = True) -> dict:
    if not dry_run and not writes_enabled():
        raise ApplicationError("Roster writes disabled", non_retryable=True)
    try:
        data = await asyncio.to_thread(fetch_google_roster)
        payload = parse_roster(**data)
    except (ValueError, FileNotFoundError) as exc:
        raise ApplicationError(str(exc), non_retryable=True) from None
    if not payload['agents'] or not payload['assignments']:
        reason = 'No valid customer support agents' if not payload['agents'] else 'No usable roster assignments'
        activity.logger.warning('Roster synchronization skipped: %s', reason)
        return {'status':'skipped','reason':reason,'total_agents':len(payload['agents']),'total_assignments':0}
    if not dry_run:
        await send_roster_to_backend(payload)
    return {'status':'preview' if dry_run else 'success','total_agents':len(payload['agents']),'total_assignments':len(payload['assignments'])}
