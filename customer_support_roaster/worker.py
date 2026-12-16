import asyncio
from temporalio.client import Client
from temporalio.worker import Worker
from customer_support_roaster.config import TEMPORAL_ADDRESS, TEMPORAL_NAMESPACE, TASK_QUEUE
from customer_support_roaster.activities.roster_sync import synchronize_support_roster
from customer_support_roaster.workflows.roster_workflow import SupportRosterWorkflow

async def main():
    client = await Client.connect(TEMPORAL_ADDRESS, namespace=TEMPORAL_NAMESPACE)
    worker = Worker(client, task_queue=TASK_QUEUE, workflows=[SupportRosterWorkflow], activities=[synchronize_support_roster])
    await worker.run()

if __name__ == '__main__':
    asyncio.run(main())
