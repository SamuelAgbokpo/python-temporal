from datetime import timedelta
from typing import Any, Dict

from temporalio import workflow


@workflow.defn(name="AccountReportWorkflow")
class AccountReportWorkflow:
    """
    Workflow that builds weekly account tables for the new report framework.
    """

    @workflow.run
    async def run(self, report_name: str = "account_report") -> Dict[str, Any]:
        workflow_time = workflow.now()

        workflow.logger.info(
            "AccountReportWorkflow started report_name=%s workflow_time=%s",
            report_name,
            workflow_time.isoformat(),
        )

        date_range = await workflow.execute_activity(
            "get_account_week_range",
            start_to_close_timeout=timedelta(seconds=180),
        )
        workflow.logger.info("Date range resolved: %s", date_range)

        tables = await workflow.execute_activity(
            "build_account_weekly_tables",
            date_range,
            start_to_close_timeout=timedelta(minutes=30),
        )
        workflow.logger.info("Weekly tables built")

        presentation = await workflow.execute_activity(
            "generate_account_report_presentation",
            args=[report_name, workflow_time.isoformat(), date_range, tables],
            start_to_close_timeout=timedelta(minutes=10),
        )
        workflow.logger.info("Presentation generated: %s", presentation)

        mail_sent = await workflow.execute_activity(
            "send_account_report_email",
            args=[report_name, workflow_time.isoformat(), presentation, tables],
            start_to_close_timeout=timedelta(minutes=5),
        )
        workflow.logger.info("Account report email sent: %s", mail_sent)

        return {
            "report_name": report_name,
            "workflow_time": workflow_time.isoformat(),
            "date_range": date_range,
            "tables": tables,
            "presentation": presentation,
            "mail_sent": mail_sent,
        }
