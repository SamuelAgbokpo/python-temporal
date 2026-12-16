# workflows/mongo_direct_daily_stream_workflow.py
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Optional

from temporalio import workflow
from common.cutoff import CUTOFF, compute_archive_window_24h


@workflow.defn(name="MongoDirectDailyStreamWorkflow")
class MongoDirectDailyStreamWorkflow:
    """
    Daily archive pipeline (no GCS):
    - compute 24h archive window based on cutoff
    - stream Mongo docs for that window into BQ staging
    - MERGE staging -> prod (idempotent)
    """

    @workflow.run
    async def run(
        self,
        collections: Optional[List[str]] = None,
        date_field: str = "updatedAt",
        bq_time_field: str = "updatedAt",
    ) -> Dict[str, Any]:
        cfg: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            start_to_close_timeout=timedelta(seconds=30),
        )

        if not collections:
            collections = await workflow.execute_activity(
                "list_mongo_collections",
                args=(cfg,),
                start_to_close_timeout=timedelta(minutes=2),
            )

        window_start_ts, window_end_ts = compute_archive_window_24h(workflow.now(), CUTOFF)

        run_id = workflow.info().workflow_id

        streamed = []
        merged = []
        ok = True

        for c in collections:
            sres = await workflow.execute_activity(
                "stream_collection_window_to_bq_staging",
                args=(cfg, c, window_start_ts, window_end_ts, date_field, bq_time_field, run_id, 500),
                start_to_close_timeout=timedelta(hours=2),
            )
            streamed.append(sres)
            if not bool(sres.get("ok", True)):
                ok = False

            mres = await workflow.execute_activity(
                "merge_from_stream_staging_to_prod",
                args=(c, bq_time_field, window_start_ts, window_end_ts),
                start_to_close_timeout=timedelta(hours=2),
            )
            merged.append(mres)

        workflow.logger.info(
            "MongoDirectDailyStreamWorkflow done. collections=%d window=[%s,%s) cutoff=%s ok=%s",
            len(collections),
            window_start_ts,
            window_end_ts,
            str(CUTOFF),
            ok,
        )

        return {
            "ok": ok,
            "collections_count": len(collections),
            "window": [window_start_ts, window_end_ts],
            "cutoff": str(CUTOFF),
            "streamed": streamed,
            "merged": merged,
        }
