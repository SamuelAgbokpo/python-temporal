from datetime import timedelta
from typing import List, Dict, Any
from temporalio import workflow

@workflow.defn(name="WeeklyReportWorkflow")
class WeeklyReportWorkflow:
    """
    Workflow that executes dual-week database queries and sends KPI summary by mail.
    """

    @workflow.run
    async def run(self, report_name: str = "business_kpi_report") -> Dict[str, Any]:
        """
        Execute database reporting pipeline and send summary via Zoho Mail.

        Args:
            report_name: Label for this report execution

        Returns:
            Results summary
        """
        workflow_time = workflow.now()

        date_range = await workflow.execute_activity(
            "get_date_range",
            start_to_close_timeout=timedelta(seconds=120),
        )

        postgres_results = await workflow.execute_activity(
            "execute_postgres_queries",
            date_range,
            start_to_close_timeout=timedelta(seconds=600),
        )

        mongo_results = await workflow.execute_activity(
            "execute_mongodb_queries",
            date_range,
            start_to_close_timeout=timedelta(seconds=3600),
        )

        business_parameters = await workflow.execute_activity(
            "calculate_business_parameters",
            args=[postgres_results, mongo_results],
            start_to_close_timeout=timedelta(seconds=360),
        )

        presentation_result = await workflow.execute_activity(
            "generate_kpi_presentation",
            args=[report_name, workflow_time.isoformat(), date_range, business_parameters],
            start_to_close_timeout=timedelta(seconds=180),
        )

        mail_payload = {
            "success": True,
            "query_name": report_name,
            "timestamp": workflow_time.isoformat(),
            "count": len(business_parameters),
            "data": [business_parameters],
            "presentation_path": presentation_result.get("presentation_path"),
            "local_presentation_path": presentation_result.get("local_presentation_path"),
            "s3_presentation_path": presentation_result.get("s3_presentation_path"),
            "presentation_meta": presentation_result,
        }

        mail_sent = await workflow.execute_activity(
            "send_to_zoho_mail",
            mail_payload,
            start_to_close_timeout=timedelta(seconds=180),
        )

        return {
            "report_name": report_name,
            "workflow_time": workflow_time.isoformat(),
            "query_success": True,
            "record_count": len(business_parameters),
            "mail_sent": mail_sent,
            "slack_sent": mail_sent,
            "date_range": date_range,
            "business_parameters": business_parameters,
            "presentation_result": presentation_result,
            "error": None,
        }


@workflow.defn
class MultiQueryWorkflow:
    """
    Workflow that executes multiple report runs in sequence.
    """

    @workflow.run
    async def run(self, report_names: List[str]) -> List[Dict[str, Any]]:
        """
        Execute multiple report runs and send each by Zoho Mail.

        Args:
            report_names: List of report labels to execute

        Returns:
            List of results summaries
        """
        results = []

        for report_name in report_names:
            try:
                result = await workflow.execute_child_workflow(
                    WeeklyReportWorkflow.run,
                    report_name,
                )
                results.append(result)

            except Exception as e:
                results.append({
                    "report_name": report_name,
                    "error": str(e),
                    "workflow_time": workflow.now().isoformat(),
                    "query_success": False,
                    "record_count": 0,
                    "mail_sent": False,
                    "slack_sent": False,
                })

        return results
