# workflows/mongo_snapshot_workflows.py

from __future__ import annotations

from datetime import timedelta
from typing import List, Tuple, Dict
import re

from temporalio import workflow

# Regexes to pull rows_before= and rows_after= from activity summaries
_ROWS_BEFORE_RE = re.compile(r"rows_before=(\d+)")
_ROWS_AFTER_RE = re.compile(r"rows_after=(\d+)")


def _extract_rows_before(summary: str) -> int | None:
    m = _ROWS_BEFORE_RE.search(summary)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def _extract_rows_after(summary: str) -> int | None:
    m = _ROWS_AFTER_RE.search(summary)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


@workflow.defn(name="MongoFullSnapshotWorkflow")
class MongoFullSnapshotWorkflow:
    """
    Full rebuild of ALL mongo_prod.* tables from mongo_staging.stg_* tables.

    Validation strategy:
      - For each collection, we query BigQuery PROD to get:
          max_prod_updated_at = MAX(updatedAt)
      - Then we query Mongo for:
          COUNT(*) WHERE updatedAt <= max_prod_updated_at
      - We compare Mongo vs PROD counts as-of that horizon.
    """

    @workflow.run
    async def run(self) -> str:
        # Discover collections from staging
        collections: List[str] = await workflow.execute_activity(
            "list_staging_collections",
            start_to_close_timeout=timedelta(minutes=2),
        )

        if not collections:
            summary = "MongoFullSnapshotWorkflow: No staging collections found."
            await self._notify_slack(
                summary=summary,
                ok=[],
                failed=[],
                rows_per_collection={},
                rows_diff_per_collection={},
                mongo_count_per_collection={},
                validation_as_of_per_collection={},
                title="Accelerate Dev – MongoDB → BigQuery Full Snapshot",
            )
            return summary

        ok: List[str] = []
        failed: List[Tuple[str, str]] = []
        rows_per_collection: Dict[str, int] = {}
        rows_diff_per_collection: Dict[str, int] = {}
        mongo_count_per_collection: Dict[str, int] = {}
        validation_as_of_per_collection: Dict[str, str] = {}

        for coll in collections:
            try:
                # 1) Snapshot staging -> prod (CREATE OR REPLACE)
                res: str = await workflow.execute_activity(
                    "snapshot_collection_from_staging",
                    args=(coll,),
                    start_to_close_timeout=timedelta(minutes=10),
                )
                workflow.logger.info("Snapshot result for %s: %s", coll, res)
                ok.append(coll)

                before = _extract_rows_before(res)
                after = _extract_rows_after(res)
                if after is not None:
                    rows_per_collection[coll] = after
                    if before is not None:
                        rows_diff_per_collection[coll] = after - before

                # 2) Get max(updatedAt) from PROD for this collection
                max_prod_iso: str | None = await workflow.execute_activity(
                    "get_bq_prod_max_updated_at",
                    args=(coll,),
                    start_to_close_timeout=timedelta(minutes=2),
                )
                if not max_prod_iso:
                    workflow.logger.info(
                        "No max_updatedAt for prod collection=%s; "
                        "skipping Mongo validation for this collection.",
                        coll,
                    )
                    continue

                validation_as_of_per_collection[coll] = max_prod_iso

                # 3) Mongo count up to that horizon
                try:
                    mongo_count: int = await workflow.execute_activity(
                        "get_mongo_collection_count",
                        args=(coll, max_prod_iso, "updatedAt"),
                        start_to_close_timeout=timedelta(minutes=2),
                    )
                    mongo_count_per_collection[coll] = mongo_count
                except Exception as e:  # noqa: BLE001
                    workflow.logger.error(
                        "get_mongo_collection_count FAILED for collection=%s: %s",
                        coll,
                        e,
                    )

            except Exception as e:  # noqa: BLE001
                msg = f"{type(e).__name__}: {e}"
                workflow.logger.error(
                    "Snapshot FAILED for collection=%s: %s",
                    coll,
                    msg,
                )
                failed.append((coll, msg))

        summary_lines = [
            "MongoFullSnapshotWorkflow completed for Accelerate Dev.",
            "Validation: Mongo vs PROD up to each collection's max(updatedAt) in PROD.",
            f"Total collections found: {len(collections)}",
            f"Snapshots OK: {len(ok)}",
            f"Snapshots FAILED: {len(failed)}",
        ]
        if ok:
            summary_lines.append(
                "OK: " + ", ".join(ok[:20]) + ("..." if len(ok) > 20 else "")
            )
        if failed:
            failed_short = ", ".join([c for c, _ in failed[:20]])
            summary_lines.append(
                "FAILED: " + failed_short + ("..." if len(failed) > 20 else "")
            )

        summary = "\n".join(summary_lines)
        workflow.logger.info(summary)

        await self._notify_slack(
            summary=summary,
            ok=ok,
            failed=[c for c, _ in failed],
            rows_per_collection=rows_per_collection,
            rows_diff_per_collection=rows_diff_per_collection,
            mongo_count_per_collection=mongo_count_per_collection,
            validation_as_of_per_collection=validation_as_of_per_collection,
            title="Accelerate Dev – MongoDB → BigQuery Full Snapshot",
        )

        return summary

    async def _notify_slack(
        self,
        summary: str,
        ok: List[str],
        failed: List[str],
        rows_per_collection: Dict[str, int],
        rows_diff_per_collection: Dict[str, int],
        mongo_count_per_collection: Dict[str, int],
        validation_as_of_per_collection: Dict[str, str],
        title: str,
    ) -> None:
        status = "success" if not failed else "warning"

        try:
            await workflow.execute_activity(
                "send_mongo_sync_slack_alert",
                args=(
                    summary,
                    title,
                    status,
                    ok,
                    failed,
                    rows_per_collection,
                    rows_diff_per_collection,
                    mongo_count_per_collection,
                    validation_as_of_per_collection,
                ),
                start_to_close_timeout=timedelta(seconds=30),
            )
        except Exception as e:  # noqa: BLE001
            workflow.logger.error(
                "Slack notification for full snapshot failed: %s",
                e,
            )


@workflow.defn(name="MongoIncrementalSnapshotWorkflow")
class MongoIncrementalSnapshotWorkflow:
    """
    Incremental MERGE of mongo_staging.stg_* into mongo_prod.*.

    Validation strategy same as full snapshot:
      - For each collection:
          max_prod_updated_at = MAX(updatedAt) in prod
          mongo_count = COUNT(*) in Mongo WHERE updatedAt <= max_prod_updated_at
      - Compare Mongo vs PROD counts as-of that horizon.
    """

    @workflow.run
    async def run(self) -> str:
        collections: List[str] = await workflow.execute_activity(
            "list_staging_collections",
            start_to_close_timeout=timedelta(minutes=2),
        )

        if not collections:
            summary = "MongoIncrementalSnapshotWorkflow: No staging collections found."
            await self._notify_slack(
                summary=summary,
                ok=[],
                failed=[],
                rows_per_collection={},
                rows_diff_per_collection={},
                mongo_count_per_collection={},
                validation_as_of_per_collection={},
                title="Accelerate Dev – MongoDB → BigQuery Incremental Snapshot",
            )
            return summary

        ok: List[str] = []
        failed: List[Tuple[str, str]] = []
        rows_per_collection: Dict[str, int] = {}
        rows_diff_per_collection: Dict[str, int] = {}
        mongo_count_per_collection: Dict[str, int] = {}
        validation_as_of_per_collection: Dict[str, str] = {}

        for coll in collections:
            try:
                # 1) Incremental MERGE staging -> prod
                res: str = await workflow.execute_activity(
                    "incremental_merge_collection_from_staging",
                    args=(coll,),
                    start_to_close_timeout=timedelta(minutes=10),
                )
                workflow.logger.info("Incremental merge result for %s: %s", coll, res)
                ok.append(coll)

                before = _extract_rows_before(res)
                after = _extract_rows_after(res)
                if after is not None:
                    rows_per_collection[coll] = after
                    if before is not None:
                        rows_diff_per_collection[coll] = after - before

                # 2) Validation horizon from PROD
                max_prod_iso: str | None = await workflow.execute_activity(
                    "get_bq_prod_max_updated_at",
                    args=(coll,),
                    start_to_close_timeout=timedelta(minutes=2),
                )
                if not max_prod_iso:
                    workflow.logger.info(
                        "No max_updatedAt for prod collection=%s; "
                        "skipping Mongo validation for this collection.",
                        coll,
                    )
                    continue

                validation_as_of_per_collection[coll] = max_prod_iso

                # 3) Mongo count up to that horizon
                try:
                    mongo_count: int = await workflow.execute_activity(
                        "get_mongo_collection_count",
                        args=(coll, max_prod_iso, "updatedAt"),
                        start_to_close_timeout=timedelta(minutes=2),
                    )
                    mongo_count_per_collection[coll] = mongo_count
                except Exception as e:  # noqa: BLE001
                    workflow.logger.error(
                        "get_mongo_collection_count FAILED for collection=%s: %s",
                        coll,
                        e,
                    )

            except Exception as e:  # noqa: BLE001
                msg = f"{type(e).__name__}: {e}"
                workflow.logger.error(
                    "MERGE FAILED for collection=%s: %s",
                    coll,
                    msg,
                )
                failed.append((coll, msg))

        summary_lines = [
            "MongoIncrementalSnapshotWorkflow completed for Accelerate Dev.",
            "Validation: Mongo vs PROD up to each collection's max(updatedAt) in PROD.",
            f"Total collections found: {len(collections)}",
            f"MERGE OK: {len(ok)}",
            f"MERGE FAILED: {len(failed)}",
        ]
        if ok:
            summary_lines.append(
                "OK: " + ", ".join(ok[:20]) + ("..." if len(ok) > 20 else "")
            )
        if failed:
            failed_short = ", ".join([c for c, _ in failed[:20]])
            summary_lines.append(
                "FAILED: " + failed_short + ("..." if len(failed) > 20 else "")
            )

        summary = "\n".join(summary_lines)
        workflow.logger.info(summary)

        await self._notify_slack(
            summary=summary,
            ok=ok,
            failed=[c for c, _ in failed],
            rows_per_collection=rows_per_collection,
            rows_diff_per_collection=rows_diff_per_collection,
            mongo_count_per_collection=mongo_count_per_collection,
            validation_as_of_per_collection=validation_as_of_per_collection,
            title="Accelerate Dev – MongoDB → BigQuery Incremental Snapshot",
        )

        return summary

    async def _notify_slack(
        self,
        summary: str,
        ok: List[str],
        failed: List[str],
        rows_per_collection: Dict[str, int],
        rows_diff_per_collection: Dict[str, int],
        mongo_count_per_collection: Dict[str, int],
        validation_as_of_per_collection: Dict[str, str],
        title: str,
    ) -> None:
        status = "success" if not failed else "warning"

        try:
            await workflow.execute_activity(
                "send_mongo_sync_slack_alert",
                args=(
                    summary,
                    title,
                    status,
                    ok,
                    failed,
                    rows_per_collection,
                    rows_diff_per_collection,
                    mongo_count_per_collection,
                    validation_as_of_per_collection,
                ),
                start_to_close_timeout=timedelta(seconds=30),
            )
        except Exception as e:  # noqa: BLE001
            workflow.logger.error(
                "Slack notification for incremental snapshot failed: %s",
                e,
            )
