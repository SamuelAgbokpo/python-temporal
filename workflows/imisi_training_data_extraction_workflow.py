import time
from datetime import timedelta
from typing import Any, Dict, List

from temporalio import workflow
from temporalio.common import RetryPolicy


BATCH_SIZE = 100


@workflow.defn(name="ImisiTrainingDataExtractionWorkflow")
class ImisiTrainingDataExtractionWorkflow:
    """
    Weekly workflow that extracts conversation data from MongoDB
    and writes JSONL training datasets for fine-tuning.
    """

    @workflow.run
    async def run(self, params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        """
        Args:
            params: Optional dict with keys:
                - anonymize_pii (bool, default True)
                - since (str YYYY-MM-DD, optional)
                - until (str YYYY-MM-DD, optional)
                - output_dir (str, default ./training_data_export/<timestamp>)
        """
        params = params or {}
        params.setdefault("anonymize_pii", True)

        if not params.get("output_dir"):
            ts = workflow.now().strftime("%Y-%m-%dT%H-%M-%S")
            params["output_dir"] = f"./training_data_export/{ts}"

        start_ts = workflow.now().isoformat()

        # Fetch distinct sender IDs
        sender_result = await workflow.execute_activity(
            "imisi_fetch_distinct_senders",
            params,
            start_to_close_timeout=timedelta(seconds=300),
        )

        senders: List[str] = sender_result["senders"]
        total_senders = sender_result["total"]

        if not senders:
            return {
                "status": "no_data",
                "message": "No senders found matching the criteria",
                "workflow_time": start_ts,
            }

        # Process senders in batches
        aggregated = {
            "users_processed": 0,
            "users_with_data": 0,
            "users_skipped_empty": 0,
            "users_skipped_error": 0,
            "intent_samples": 0,
            "entity_samples": 0,
            "dialogue_turns": 0,
            "recommendation_records": 0,
            "raw_conversations": 0,
            "intent_distribution": {},
            "outcome_distribution": {},
            "entity_present_counts": {},
            "entity_total_counts": {},
        }

        batches = [
            senders[i : i + BATCH_SIZE]
            for i in range(0, len(senders), BATCH_SIZE)
        ]

        for batch in batches:
            batch_stats = await workflow.execute_activity(
                "imisi_extract_training_data_batch",
                args=[batch, params],
                start_to_close_timeout=timedelta(seconds=1800),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=10),
                ),
            )

            # Merge batch stats into aggregated
            for key in [
                "users_processed", "users_with_data", "users_skipped_empty",
                "users_skipped_error", "intent_samples", "entity_samples",
                "dialogue_turns", "recommendation_records", "raw_conversations",
            ]:
                aggregated[key] += batch_stats.get(key, 0)

            for dist_key in ["intent_distribution", "outcome_distribution",
                             "entity_present_counts", "entity_total_counts"]:
                for k, v in batch_stats.get(dist_key, {}).items():
                    aggregated[dist_key][k] = aggregated[dist_key].get(k, 0) + v

        # Write extraction summary
        summary = await workflow.execute_activity(
            "imisi_write_extraction_summary",
            args=[aggregated, params],
            start_to_close_timeout=timedelta(seconds=120),
        )

        # Upload to GCS and clean up local files
        gcs_result = await workflow.execute_activity(
            "imisi_upload_training_data_to_gcs",
            params,
            start_to_close_timeout=timedelta(seconds=600),
            retry_policy=RetryPolicy(
                maximum_attempts=3,
                initial_interval=timedelta(seconds=10),
            ),
        )

        return {
            "status": "completed",
            "workflow_time": start_ts,
            "total_senders": total_senders,
            "batches_processed": len(batches),
            "gcs_prefix": gcs_result.get("gcs_prefix"),
            "gcs_uris": gcs_result.get("gcs_uris"),
            "files_uploaded": gcs_result.get("files_uploaded"),
            "summary": summary,
        }
