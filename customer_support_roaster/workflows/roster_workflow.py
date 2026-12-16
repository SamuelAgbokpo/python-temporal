from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy

@workflow.defn
class SupportRosterWorkflow:
    @workflow.run
    async def run(self, dry_run: bool = True) -> dict:
        return await workflow.execute_activity('synchronize_support_roster', dry_run, result_type=dict, start_to_close_timeout=timedelta(minutes=3), schedule_to_close_timeout=timedelta(minutes=12), retry_policy=RetryPolicy(initial_interval=timedelta(seconds=10),maximum_interval=timedelta(minutes=1),maximum_attempts=3))
