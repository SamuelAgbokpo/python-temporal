from google.cloud import bigquery
from temporalio import activity

from mongo_to_bigquery_etl.config import build_collection_configs, load_config
from mongo_to_bigquery_etl.service import SyncService


def _verify_batch_parity(config, batch_id: str, expected_count: int) -> str:
    try:
        client = bigquery.Client(project=config.gcp_project_id)
        sql = f"SELECT COUNT(*) AS c FROM `{config.raw_table_id}` WHERE batch_id = @batch_id"
        job = client.query(
            sql,
            job_config=bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("batch_id", "STRING", batch_id)]
            ),
        )
        actual_count = int(list(job.result())[0]["c"])
        return "MATCH" if actual_count == expected_count else "MISMATCH"
    except Exception as e:
        return f"ERROR: {str(e)}"


@activity.defn(name="run_etl_activity")
async def run_etl_activity(mode: str, days: int, batch_size: int) -> dict:
    base_config = load_config()
    results = []
    total_rows = 0
    for config in build_collection_configs(base_config):
        service = SyncService(config)
        batch_id, total, start_ts, end_ts = service.run_sync(mode, days, batch_size)
        total_rows += total
        parity_status = _verify_batch_parity(config, batch_id, total)
        results.append(
            {
                "collection": config.mongo_collection,
                "raw_table": config.raw_table_id,
                "curated_table": config.curated_table_id,
                "batch_id": batch_id,
                "total": total,
                "parity_status": parity_status,
                "start_ts": str(start_ts),
                "end_ts": str(end_ts),
            }
        )
    return {
        "mode": mode,
        "days": days,
        "total_rows": total_rows,
        "collections": results,
    }
