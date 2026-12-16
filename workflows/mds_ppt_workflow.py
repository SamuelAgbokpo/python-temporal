from temporalio import workflow, activity

@workflow.defn(name="mds_ppt_workflow")
class MDSPPTWorkflow:
    @workflow.run
    async def run(self, uri, db_name, collection_name, output_path):
        # Call aggregate_by_service activity
        service_results = await workflow.execute_activity(
            "aggregate_by_service",
            uri, db_name, collection_name,
            schedule_to_close_timeout=timedelta(minutes=5)
        )
        # Call aggregate_by_util activity
        util_results = await workflow.execute_activity(
            "aggregate_by_util",
            uri, db_name, collection_name,
            schedule_to_close_timeout=timedelta(minutes=5)
        )
        # Call generate_mds_ppt activity
        ppt_path = await workflow.execute_activity(
            "generate_mds_ppt",
            service_results, util_results, output_path,
            schedule_to_close_timeout=timedelta(minutes=5)
        )
        return ppt_path

from datetime import timedelta
