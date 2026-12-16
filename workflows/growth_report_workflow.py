from datetime import timedelta
from typing import Any, Dict

from temporalio import workflow


@workflow.defn(name="GrowthReportWorkflow")
class GrowthReportWorkflow:
    """
    Workflow that builds weekly growth report slides and files.
    """

    @workflow.run
    async def run(self, report_name: str = "growth_report") -> Dict[str, Any]:
        workflow_time = workflow.now()

        workflow.logger.info(
            "GrowthReportWorkflow started report_name=%s workflow_time=%s",
            report_name,
            workflow_time.isoformat(),
        )

        date_range = await workflow.execute_activity(
            "get_growth_week_range",
            start_to_close_timeout=timedelta(seconds=180),
        )
        workflow.logger.info("Growth date range resolved: %s", date_range)

        tables = await workflow.execute_activity(
            "build_growth_weekly_tables",
            date_range,
            start_to_close_timeout=timedelta(minutes=60),
        )
        workflow.logger.info("Growth weekly tables built")

        presentation = await workflow.execute_activity(
            "generate_growth_presentation",
            args=[report_name, workflow_time.isoformat(), date_range, tables],
            start_to_close_timeout=timedelta(minutes=10),
        )
        workflow.logger.info("Growth presentation generated: %s", presentation)

        mail_sent = await workflow.execute_activity(
            "send_growth_report_email",
            args=[report_name, workflow_time.isoformat(), presentation, tables],
            start_to_close_timeout=timedelta(minutes=5),
        )
        workflow.logger.info("Growth report email sent: %s", mail_sent)

        return {
            "report_name": report_name,
            "workflow_time": workflow_time.isoformat(),
            "date_range": date_range,
            "tables": tables,
            "presentation": presentation,
            "mail_sent": mail_sent,
        }
