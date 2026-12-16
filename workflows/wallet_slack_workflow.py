from temporalio import workflow
from datetime import timedelta
from activities.wallet_slack_activities import fetch_wallet_summary, send_wallet_summary_to_slack

@workflow.defn
class WalletReversalSlackWorkflow:
    @workflow.run
    async def run(self) -> None:
        summary = await workflow.execute_activity(
            fetch_wallet_summary,
             schedule_to_close_timeout=timedelta(seconds=60),
        )
        await workflow.execute_activity(
            send_wallet_summary_to_slack,
            summary,
            schedule_to_close_timeout=timedelta(seconds=30),
        )