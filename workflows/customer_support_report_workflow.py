from datetime import timedelta

from temporalio import workflow


@workflow.defn(name="CustomerSupportReportWorkflow")
class CustomerSupportReportWorkflow:
    @workflow.run
    async def run(self) -> str:
        result = await workflow.execute_activity(
            "generate_customer_support_report_ppt",
            start_to_close_timeout=timedelta(minutes=45),
        )
        await workflow.execute_activity(
            "send_generated_report_email",
            args=["customer_service", result],
            start_to_close_timeout=timedelta(minutes=10),
        )
        workflow.logger.info("Customer support report generation completed: %s", result)
        return result
