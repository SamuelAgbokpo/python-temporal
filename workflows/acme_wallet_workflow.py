import logging
from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy

# Configure logging
logger = logging.getLogger(__name__)


@workflow.defn
class ACMEWalletBalanceWorkflow:
    """
    Temporal workflow for monitoring ACME wallet balance.
    Checks wallet balance every 10 minutes and alerts when below 20M NGN.
    """
    
    @workflow.run
    async def run(self) -> str:
        """Main workflow execution for ACME wallet balance monitoring."""
        try:
            logger.info("Starting ACME wallet balance monitoring workflow")
            
            # Step 1: Fetch ACME wallet balance from PostgreSQL
            wallet_data = await workflow.execute_activity(
                "fetch_acme_wallet_balance",
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1),
                    maximum_interval=timedelta(seconds=10),
                    maximum_attempts=3,
                ),
            )
            
            if not wallet_data:
                logger.warning("No wallet data found for ACME")
                return "Workflow completed: No wallet data found"
            
            # Step 2: Check if balance is below threshold
            alert_data = await workflow.execute_activity(
                "check_acme_balance_threshold",
                wallet_data,
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1),
                    maximum_interval=timedelta(seconds=5),
                    maximum_attempts=2,
                ),
            )
            
            # Step 3: Send alert if balance is below threshold
            if alert_data:
                await workflow.execute_activity(
                    "send_acme_slack_alert",
                    alert_data,
                    start_to_close_timeout=timedelta(minutes=2),
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=2),
                        maximum_interval=timedelta(seconds=10),
                        maximum_attempts=3,
                    ),
                )
                balance = alert_data['current_balance']
                logger.info(f"ACME wallet workflow completed: Alert sent (Balance: ₦{balance:,.2f})")
                return f"Workflow completed: Alert sent for balance ₦{balance:,.2f}"
            else:
                logger.info("ACME wallet workflow completed: Balance is above threshold")
                return "Workflow completed: No alert needed"
        
        except Exception as e:
            logger.error(f"ACME wallet workflow error: {e}")
            raise