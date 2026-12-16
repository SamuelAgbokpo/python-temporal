from datetime import timedelta
from temporalio import workflow

@workflow.defn
class PowerTransactionWorkflow:
    @workflow.run
    async def run(self):
        result = await workflow.execute_activity(
            "check_prepaid_token",
            task_queue="main-task-queue",
            schedule_to_close_timeout=timedelta(seconds=600),
        )
        return result
