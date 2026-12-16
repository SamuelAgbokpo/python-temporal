from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities.monthly_funding_summary import (
        generate_monthly_funding_summary,
        send_monthly_funding_summary_email,
    )


@workflow.defn
class MonthlyFundingSummaryWorkflow:
    @workflow.run
    async def run(self, reference_date: str | None = None):
        workflow.logger.info(
            "Monthly funding summary workflow started reference_date=%s",
            reference_date,
        )
        workflow.logger.info("Executing activity: generate_monthly_funding_summary")
        summary = await workflow.execute_activity(
            generate_monthly_funding_summary,
            reference_date,
            start_to_close_timeout=timedelta(minutes=30),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=5),
                maximum_interval=timedelta(minutes=2),
                maximum_attempts=3,
            ),
        )
        workflow.logger.info(
            "Activity completed: generate_monthly_funding_summary report_month=%s",
            summary.get("report_month"),
        )

        workflow.logger.info("Executing activity: send_monthly_funding_summary_email")
        email_status = await workflow.execute_activity(
            send_monthly_funding_summary_email,
            summary,
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=5),
                maximum_interval=timedelta(seconds=30),
                maximum_attempts=3,
            ),
        )
        workflow.logger.info(
            "Activity completed: send_monthly_funding_summary_email status=%s",
            email_status.get("status"),
        )
        workflow.logger.info("Monthly funding summary workflow completed")
        return {
            "summary": summary,
            "email": email_status,
        }
