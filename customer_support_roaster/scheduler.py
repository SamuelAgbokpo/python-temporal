import argparse
import asyncio
from temporalio.client import Client
from customer_support_roaster.config import TEMPORAL_ADDRESS, TEMPORAL_NAMESPACE, ROSTER_SCHEDULE_ID, ENABLE_ROSTER_SCHEDULE
from customer_support_roaster.schedule import ensure_roster_schedule

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['register', 'pause', 'resume', 'trigger'], nargs='?', default='register')
    args = parser.parse_args()
    client = await Client.connect(TEMPORAL_ADDRESS, namespace=TEMPORAL_NAMESPACE)
    handle = client.get_schedule_handle(ROSTER_SCHEDULE_ID)
    if args.action == 'register':
        await ensure_roster_schedule(client)
    elif args.action == 'pause':
        await handle.pause(note='Operator paused roster sync')
    else:
        if not ENABLE_ROSTER_SCHEDULE:
            raise RuntimeError('Roster schedule is disabled')
        # Refresh the persisted action before triggering or resuming.
        await ensure_roster_schedule(client)
        if args.action == 'trigger':
            await handle.trigger()
        else:
            await handle.unpause(note='Operator enabled roster schedule')

if __name__ == '__main__':
    asyncio.run(main())
