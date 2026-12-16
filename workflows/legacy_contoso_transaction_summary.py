from datetime import timedelta
from temporalio import workflow
from activities.legacy_contoso_transaction_summary import query_transaction_summary_and_alert
from temporalio.common import RetryPolicy

@workflow.defn
class LegacyTransactionSummarySlackAlertWorkflow:

    @workflow.run
    async def run(self):
        workflow.logger.info("🚀 Slack Alert Workflow started")

        # Run activity
        result = await workflow.execute_activity(
            query_transaction_summary_and_alert,
            start_to_close_timeout=timedelta(seconds=60),   # increased timeout
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=5),
                maximum_interval=timedelta(seconds=20),
                maximum_attempts=3,
            )
        )

        workflow.logger.info(f"✅ Activity completed with result: {result}")
        return result


