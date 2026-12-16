from datetime import timedelta

from temporalio import workflow


@workflow.defn(name="ETLPipelineWorkflow")
class ETLPipelineWorkflow:
    @workflow.run
    async def run(self, mode: str = "incremental", days: int = 28, batch_size: int = 1000) -> dict:
        result = await workflow.execute_activity(
            "run_etl_activity",
            args=[mode, days, batch_size],
            start_to_close_timeout=timedelta(hours=12),
            schedule_to_close_timeout=timedelta(hours=13),
        )
        return result
