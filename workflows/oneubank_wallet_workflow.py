import logging
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

logger = logging.getLogger(__name__)


@workflow.defn
class OneUBankWalletBalanceWorkflow:
    """Monitor the 1UBank wallet and alert below ₦100,000."""

    @workflow.run
    async def run(self) -> str:
        wallet_data = await workflow.execute_activity(
            "fetch_oneubank_wallet_balance",
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=1),
                maximum_interval=timedelta(seconds=10),
                maximum_attempts=3,
            ),
        )
        if not wallet_data:
            return "Workflow completed: No 1UBank wallet data found"

        alert_data = await workflow.execute_activity(
            "check_oneubank_balance_threshold",
            wallet_data,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=1),
                maximum_interval=timedelta(seconds=5),
                maximum_attempts=2,
            ),
        )
        if not alert_data:
            return "Workflow completed: 1UBank balance is above threshold"

        await workflow.execute_activity(
            "send_oneubank_slack_alert",
            alert_data,
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=2),
                maximum_interval=timedelta(seconds=10),
                maximum_attempts=3,
            ),
        )
        balance = alert_data["current_balance"]
        logger.info("1UBank wallet alert sent (balance ₦%.2f)", balance)
        return f"Workflow completed: 1UBank alert sent for balance ₦{balance:,.2f}"
