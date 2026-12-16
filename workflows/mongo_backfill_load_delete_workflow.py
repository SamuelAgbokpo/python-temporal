# workflows/mongo_backfill_load_delete_workflow.py
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Optional

from temporalio import workflow
from common.cutoff import CUTOFF, parse_iso_z


def _to_iso_z(dt) -> str:
    s = dt.isoformat().replace("+00:00", "Z")
    return s if s.endswith("Z") else s + "Z"


def _add_days_iso(ts: str, days: int) -> str:
    d = parse_iso_z(ts) + timedelta(days=days)
    return _to_iso_z(d)


@workflow.defn(name="MongoBackfillLoadDeleteWorkflow")
class MongoBackfillLoadDeleteWorkflow:
    """
    One-time backfill:
      - Export old data (older than now - CUTOFF) in batches
      - Load to BQ staging
      - Merge to BQ prod
      - Validate counts (window)
      - Delete same window from Mongo (dry_run supported)

    IMPORTANT:
      - export_mongo_window_to_gcs(config, start_ts, end_ts) takes 3 args
      - Put collections/date_field inside config before calling
    """

    @workflow.run
    async def run(
        self,
        dry_run: bool = True,
        require_validation_ok: bool = True,
        date_field: str = "updatedAt",
        bq_time_field: str = "updatedAt",
        batch_days: int = 30,
        collections: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        mongo_cfg: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            args=(),
            start_to_close_timeout=timedelta(seconds=30),
        )

        # allow env override
        date_field = str(mongo_cfg.get("date_field", date_field))
        bq_time_field = str(mongo_cfg.get("time_field", bq_time_field))

        if not collections:
            collections = await workflow.execute_activity(
                "list_mongo_collections",
                args=(mongo_cfg,),
                start_to_close_timeout=timedelta(minutes=2),
            )

        # apply include/exclude if you already support it in build_mongo_config
        include_raw = str(mongo_cfg.get("collection_include") or "")
        exclude_raw = str(mongo_cfg.get("collection_exclude") or "")
        include = {c.strip() for c in include_raw.split(",") if c.strip()}
        exclude = {c.strip() for c in exclude_raw.split(",") if c.strip()}
        if include:
            collections = [c for c in collections if c in include]
        if exclude:
            collections = [c for c in collections if c not in exclude]

        if not collections:
            return {"ok": True, "message": "No collections to process", "dry_run": dry_run}

        now = workflow.now()
        archive_end_dt = now - CUTOFF
        archive_end_ts = _to_iso_z(archive_end_dt)

        workflow.logger.info(
            "Backfill starting collections=%d cutoff=%s archive_end=%s batch_days=%d dry_run=%s",
            len(collections),
            str(CUTOFF),
            archive_end_ts,
            int(batch_days),
            bool(dry_run),
        )

        # find earliest doc date across collections
        earliest_ts: Optional[str] = None
        for c in collections:
            cfg_for_earliest = dict(mongo_cfg)
            cfg_for_earliest["collection"] = c
            cfg_for_earliest["date_field"] = date_field

            ts = await workflow.execute_activity(
                "get_earliest_doc_date",
                args=(cfg_for_earliest,),
                start_to_close_timeout=timedelta(minutes=5),
            )

            if ts:
                if earliest_ts is None or parse_iso_z(ts) < parse_iso_z(earliest_ts):
                    earliest_ts = ts

        if not earliest_ts:
            return {
                "ok": True,
                "message": "No documents found. Nothing to backfill.",
                "dry_run": dry_run,
                "cutoff": str(CUTOFF),
                "archive_end_ts": archive_end_ts,
            }

        if parse_iso_z(earliest_ts) >= parse_iso_z(archive_end_ts):
            return {
                "ok": True,
                "message": "No old data to backfill (earliest >= archive_end).",
                "dry_run": dry_run,
                "earliest_ts": earliest_ts,
                "archive_end_ts": archive_end_ts,
                "cutoff": str(CUTOFF),
            }

        window_start = earliest_ts

        totals = {"matched_total": 0, "deleted_total": 0, "batches": 0}
        batch_results: List[Dict[str, Any]] = []

        while parse_iso_z(window_start) < parse_iso_z(archive_end_ts):
            window_end = _add_days_iso(window_start, int(batch_days))
            if parse_iso_z(window_end) > parse_iso_z(archive_end_ts):
                window_end = archive_end_ts

            workflow.logger.info("Backfill batch window=[%s,%s)", window_start, window_end)

            # ✅ IMPORTANT: pass ONLY 3 args and store extras inside config
            export_cfg = dict(mongo_cfg)
            export_cfg["collections"] = collections
            export_cfg["date_field"] = date_field

            await workflow.execute_activity(
                "export_mongo_window_to_gcs",
                args=(export_cfg, window_start, window_end),
                start_to_close_timeout=timedelta(hours=6),
            )

            await workflow.execute_activity(
                "load_all_parquet_to_bq_staging",
                args=(),
                start_to_close_timeout=timedelta(hours=6),
            )

            await workflow.execute_child_workflow(
                "BqMergeAllCollectionsWorkflow",
                args=(),
            )

            validation_report: Dict[str, Any] = await workflow.execute_activity(
                "validate_mongo_vs_bq_counts",
                args=(mongo_cfg, collections, window_start, window_end, date_field, bq_time_field),
                start_to_close_timeout=timedelta(minutes=60),
            )

            validation_ok = bool(validation_report.get("ok", False))
            if require_validation_ok and not validation_ok:
                return {
                    "ok": False,
                    "message": "Validation failed; aborting before deletion.",
                    "dry_run": dry_run,
                    "require_validation_ok": require_validation_ok,
                    "cutoff": str(CUTOFF),
                    "window": [window_start, window_end],
                    "validation_report": validation_report,
                    "processed_batches": totals["batches"],
                }

            batch_matched = 0
            batch_deleted = 0
            per_collection: List[Dict[str, Any]] = []

            for c in collections:
                r = await workflow.execute_activity(
                    "delete_mongo_docs_in_window",
                    args=(c, mongo_cfg, window_start, window_end, date_field, dry_run),
                    start_to_close_timeout=timedelta(hours=2),
                )
                per_collection.append(r)
                batch_matched += int(r.get("matched_count", 0))
                batch_deleted += int(r.get("deleted_count", 0))

            totals["matched_total"] += batch_matched
            totals["deleted_total"] += batch_deleted
            totals["batches"] += 1

            batch_results.append(
                {
                    "window": [window_start, window_end],
                    "validation_ok": validation_ok,
                    "batch_matched": batch_matched,
                    "batch_deleted": batch_deleted,
                    "results": per_collection,
                    "validation_report": validation_report,
                }
            )

            window_start = window_end

        return {
            "ok": True,
            "message": "Backfill completed." if not dry_run else "Backfill dry-run completed.",
            "dry_run": dry_run,
            "require_validation_ok": require_validation_ok,
            "cutoff": str(CUTOFF),
            "archive_end_ts": archive_end_ts,
            "collections_count": len(collections),
            "batch_days": int(batch_days),
            **totals,
            "batches_results": batch_results,
        }
