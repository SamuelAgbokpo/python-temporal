from datetime import timedelta

from temporalio import workflow


@workflow.defn(name="OperationReportWorkflow")
class OperationReportWorkflow:
    @workflow.run
    async def run(self) -> str:
        result = await workflow.execute_activity(
            "generate_operation_report_ppt",
            start_to_close_timeout=timedelta(minutes=45),
        )
        await workflow.execute_activity(
            "send_generated_report_email",
            args=["operations", result],
            start_to_close_timeout=timedelta(minutes=10),
        )
        workflow.logger.info("Operation report generation completed: %s", result)
        return result
