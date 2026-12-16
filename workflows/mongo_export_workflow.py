# workflows/mongo_export_workflow.py
from __future__ import annotations

from datetime import timedelta, datetime
from typing import Dict, Any, List, Optional

from temporalio import workflow

from common.cutoff import CUTOFF, compute_archive_window_24h


@workflow.defn(name="MongoExportWorkflow")
class MongoExportWorkflow:
    """
    Your existing monthly/backfill exporter (kept as-is conceptually).
    """

    @workflow.run
    async def run(self, initial_config: Optional[Dict[str, Any]] = None) -> str:
        # Build config via activity
        config: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            args=(),
            start_to_close_timeout=timedelta(seconds=30),
        )
        if not isinstance(config, dict):
            raise RuntimeError("build_mongo_config returned invalid config")

        now = workflow.now()
        cutoff_dt = now - CUTOFF
        cutoff_year, cutoff_month = cutoff_dt.year, cutoff_dt.month

        workflow.logger.info(
            "MongoExportWorkflow starting. cutoff_dt=%s (year=%d, month=%d)",
            cutoff_dt.isoformat(),
            cutoff_year,
            cutoff_month,
        )

        results: List[str] = []

        collections = await workflow.execute_activity(
            "list_mongo_collections",
            args=(config,),
            start_to_close_timeout=timedelta(minutes=2),
        )

        include_raw = config.get("collection_include") or ""
        exclude_raw = config.get("collection_exclude") or ""
        include = {c.strip() for c in include_raw.split(",") if c.strip()}
        exclude = {c.strip() for c in exclude_raw.split(",") if c.strip()}

        if include:
            collections = [c for c in collections if c in include]
        if exclude:
            collections = [c for c in collections if c not in exclude]

        workflow.logger.info(
            "Collections to process after include/exclude filter: %s",
            ", ".join(collections) or "(none)",
        )
        if not collections:
            return "No collections to process."

        max_months: Optional[int] = None
        try:
            if config.get("max_months"):
                max_months = int(config["max_months"])
        except Exception:
            max_months = None

        for collection in collections:
            workflow.logger.info("🚀 Starting export for collection: %s", collection)
            coll_config = {**config, "collection": collection}

            earliest_str = await workflow.execute_activity(
                "get_earliest_doc_date",
                args=(coll_config,),
                start_to_close_timeout=timedelta(minutes=2),
            )
            if not earliest_str:
                msg = f"{collection}: No documents found (earliest date is None)"
                workflow.logger.info(msg)
                results.append(msg)
                continue

            earliest = datetime.fromisoformat(earliest_str)
            workflow.logger.info(
                "%s: earliest %s in field %s",
                collection,
                earliest.isoformat(),
                coll_config.get("date_field", "updatedAt"),
            )

            year, month = cutoff_year, cutoff_month
            months_done = 0

            while (year > earliest.year) or (year == earliest.year and month >= earliest.month):
                if max_months is not None and months_done >= max_months:
                    workflow.logger.info("%s: Reached max_months=%d, stopping", collection, max_months)
                    break

                workflow.logger.info("📦 %s → Processing %04d-%02d (cutoff-based export)", collection, year, month)

                export_result = await workflow.execute_activity(
                    "export_mongo_month_to_gcs",
                    args=(year, month, coll_config),
                    start_to_close_timeout=timedelta(minutes=10),
                    schedule_to_close_timeout=timedelta(minutes=20),
                )
                results.append(str(export_result))
                months_done += 1

                month -= 1
                if month == 0:
                    month = 12
                    year -= 1

        exported = sum(1 for r in results if isinstance(r, str) and r.startswith("gs://"))
        skipped = sum(1 for r in results if isinstance(r, str) and "No docs" in r)

        summary = (
            f"Completed export for {len(collections)} collections. "
            f"exported_files={exported}, skipped_empty_months={skipped}. "
            f"cutoff_dt={cutoff_dt.isoformat()} (older than {CUTOFF})."
        )
        workflow.logger.info(summary)
        return summary


@workflow.defn(name="MongoDailyRollingArchiveWorkflow")
class MongoDailyRollingArchiveWorkflow:
    """
    NEW: Rolling daily archive exporter.

    Every run exports the 24h window that just became "older than CUTOFF":
      archive_end   = now - CUTOFF
      archive_start = archive_end - 24h
    Window is [archive_start, archive_end)
    """

    @workflow.run
    async def run(self) -> str:
        config: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            args=(),
            start_to_close_timeout=timedelta(seconds=30),
        )
        if not isinstance(config, dict):
            raise RuntimeError("build_mongo_config returned invalid config")

        now = workflow.now()
        start_ts, end_ts = compute_archive_window_24h(now, CUTOFF)

        workflow.logger.info(
            "MongoDailyRollingArchiveWorkflow starting. window=[%s, %s) cutoff=%s",
            start_ts,
            end_ts,
            str(CUTOFF),
        )

        collections = await workflow.execute_activity(
            "list_mongo_collections",
            args=(config,),
            start_to_close_timeout=timedelta(minutes=2),
        )

        include_raw = config.get("collection_include") or ""
        exclude_raw = config.get("collection_exclude") or ""
        include = {c.strip() for c in include_raw.split(",") if c.strip()}
        exclude = {c.strip() for c in exclude_raw.split(",") if c.strip()}

        if include:
            collections = [c for c in collections if c in include]
        if exclude:
            collections = [c for c in collections if c not in exclude]

        if not collections:
            return "No collections to process."

        results: List[str] = []
        for collection in collections:
            coll_config = {**config, "collection": collection}
            workflow.logger.info("🕒 Rolling archive export: %s window=[%s, %s)", collection, start_ts, end_ts)

            r = await workflow.execute_activity(
                "export_mongo_window_to_gcs",
                args=(start_ts, end_ts, coll_config),
                start_to_close_timeout=timedelta(minutes=15),
                schedule_to_close_timeout=timedelta(minutes=30),
            )
            results.append(str(r))

        exported = sum(1 for r in results if isinstance(r, str) and r.startswith("gs://"))
        empty = sum(1 for r in results if isinstance(r, str) and "No docs in window" in r)

        summary = (
            f"Daily rolling archive completed. collections={len(collections)}, "
            f"exported_files={exported}, empty_collections={empty}, window=[{start_ts}, {end_ts}), cutoff={CUTOFF}"
        )
        workflow.logger.info(summary)
        return summary
