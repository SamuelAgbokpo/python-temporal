# workflows/mongo_daily_incremental_workflow.py
from __future__ import annotations

from datetime import timedelta
from typing import Dict, Any, List, Optional

from temporalio import workflow


@workflow.defn(name="MongoDailyIncrementalWorkflow")
class MongoDailyIncrementalWorkflow:
    """
    Daily incremental sync (last 24h rolling):
      1) build_mongo_config
      2) list_mongo_collections (unless user passes collections)
      3) export_mongo_window_to_gcs per collection (updatedAt window)
      4) load_parquet_prefix_to_bq_staging for this run prefix only
      5) merge_collection_from_staging for collections that exported files
      6) validate_mongo_vs_bq_counts in the same 24h window (optional but included)
    """

    @workflow.run
    async def run(self, collections: Optional[List[str]] = None) -> Dict[str, Any]:
        cfg: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            start_to_close_timeout=timedelta(minutes=2),
        )

        # 24h rolling window
        end_dt = workflow.now().replace(microsecond=0)
        start_dt = (end_dt - timedelta(days=1)).replace(microsecond=0)

        # format like 2025-12-08T13:50:30Z
        start_ts = start_dt.isoformat().replace("+00:00", "") + "Z"
        end_ts = end_dt.isoformat().replace("+00:00", "") + "Z"

        # run-specific prefix => loader loads only this run’s files
        run_id = workflow.info().run_id
        gcs_prefix = f"mongo_inc/run_id={run_id}/"

        # collections list
        if not collections:
            collections = await workflow.execute_activity(
                "list_mongo_collections",
                args=(cfg,),
                start_to_close_timeout=timedelta(minutes=5),
            )

        include_raw = (cfg.get("collection_include") or "").strip()
        exclude_raw = (cfg.get("collection_exclude") or "").strip()
        include = {c.strip() for c in include_raw.split(",") if c.strip()}
        exclude = {c.strip() for c in exclude_raw.split(",") if c.strip()}

        if include:
            collections = [c for c in collections if c in include]
        if exclude:
            collections = [c for c in collections if c not in exclude]

        collections = sorted(set(collections or []))
        if not collections:
            return {
                "ok": True,
                "note": "No collections to process after include/exclude filtering.",
                "start_ts": start_ts,
                "end_ts": end_ts,
            }

        workflow.logger.info(
            "Daily incremental start window=[%s,%s) collections=%d gcs_prefix=%s",
            start_ts,
            end_ts,
            len(collections),
            gcs_prefix,
        )

        exported_collections: List[str] = []
        export_summaries: List[Dict[str, Any]] = []

        # Export per collection (sequential for safety)
        for c in collections:
            res: Dict[str, Any] = await workflow.execute_activity(
                "export_mongo_window_to_gcs",
                args=(c, start_ts, end_ts, gcs_prefix, cfg),
                start_to_close_timeout=timedelta(minutes=20),
                schedule_to_close_timeout=timedelta(minutes=40),
            )
            export_summaries.append(res)
            if int(res.get("files_written", 0)) > 0:
                exported_collections.append(c)

        # Load only the prefix for this run
        load_summary: str = await workflow.execute_activity(
            "load_parquet_prefix_to_bq_staging",
            args=(gcs_prefix, None),
            start_to_close_timeout=timedelta(minutes=60),
        )

        # Merge only collections that exported something
        merge_summaries: List[str] = []
        for c in exported_collections:
            s: str = await workflow.execute_activity(
                "merge_collection_from_staging",
                args=(c,),
                start_to_close_timeout=timedelta(minutes=30),
            )
            merge_summaries.append(s)

        # Validate same window (counts)
        report: Dict[str, Any] = await workflow.execute_activity(
            "validate_mongo_vs_bq_counts",
            args=(exported_collections, cfg, start_ts, end_ts, "updatedAt", "updatedAt"),
            start_to_close_timeout=timedelta(minutes=60),
        )

        ok = bool(report.get("ok", False))
        return {
            "ok": ok,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "gcs_prefix": gcs_prefix,
            "collections_total": len(collections),
            "collections_exported": exported_collections,
            "export_summaries": export_summaries,
            "load_summary": load_summary,
            "merge_summaries": merge_summaries,
            "validation_report": report,
        }
