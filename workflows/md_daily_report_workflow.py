from datetime import timedelta
from typing import Any, Dict

from temporalio import workflow


@workflow.defn(name="MDDailyReport")
class MDDailyReportWorkflow:
    """
    Workflow that builds daily MD (Managing Director) report and sends to Slack.
    """

    @workflow.run
    async def run(self, report_name: str = "md_daily_report") -> Dict[str, Any]:
        workflow_time = workflow.now()

        # Check if the workflow was started by a schedule/backfill
        scheduled_times = workflow.info().search_attributes.get("TemporalScheduledStartTime")
        if scheduled_times:
            workflow_time = scheduled_times[0]

        workflow.logger.info(
            "MDDailyReportWorkflow started report_name=%s workflow_time=%s",
            report_name,
            workflow_time.isoformat(),
        )

        workflow.logger.info(
            "⏳ Scheduling activity 'get_md_day_range' with time: %s", 
            workflow_time.isoformat()
        )
        
        date_range = await workflow.execute_activity(
            "get_md_day_range",
            args=[workflow_time.isoformat()],
            start_to_close_timeout=timedelta(minutes=10),
        )
        
        workflow.logger.info(
            "✅ Activity 'get_md_day_range' completed successfully. Result: %s", 
            date_range
        )

        metrics_data = await workflow.execute_activity(
            "build_md_daily_metrics",
            date_range,
            start_to_close_timeout=timedelta(hours=2),
        )
        workflow.logger.info("MD daily metrics built")

        slack_sent = await workflow.execute_activity(
            "send_md_slack_report",
            metrics_data,
            start_to_close_timeout=timedelta(minutes=30),
        )
        workflow.logger.info("MD report sent to Slack: %s", slack_sent)

        return {
            "report_name": report_name,
            "workflow_time": workflow_time.isoformat(),
            "date_range": date_range,
            "metrics": metrics_data.get("metrics"),
            "slack_sent": slack_sent,
        }
