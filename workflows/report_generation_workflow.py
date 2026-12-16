from datetime import timedelta

from temporalio import workflow


@workflow.defn(name="ReportGenerationWorkflow")
class ReportGenerationWorkflow:
    @workflow.run
    async def run(self, report_name: str | None = None) -> str:
        result = await workflow.execute_activity(
            "generate_reports_ppt",
            start_to_close_timeout=timedelta(minutes=45),
        )
        await workflow.execute_activity(
            "send_generated_report_email",
            args=["growth", result],
            start_to_close_timeout=timedelta(minutes=10),
        )
        workflow.logger.info("Report generation completed: %s", result)
        return result
