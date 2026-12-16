import argparse, asyncio
from uuid import uuid4
from temporalio.client import Client
from customer_support_roaster.config import TEMPORAL_ADDRESS, TEMPORAL_NAMESPACE, TASK_QUEUE, ROSTER_ENVIRONMENT
from customer_support_roaster.workflows.roster_workflow import SupportRosterWorkflow

async def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--apply',action='store_true'); args=parser.parse_args()
    client=await Client.connect(TEMPORAL_ADDRESS, namespace=TEMPORAL_NAMESPACE)
    print(await client.execute_workflow(SupportRosterWorkflow.run,not args.apply,id=f'roster-{ROSTER_ENVIRONMENT}-manual-{uuid4()}',task_queue=TASK_QUEUE))

if __name__ == '__main__': asyncio.run(main())
