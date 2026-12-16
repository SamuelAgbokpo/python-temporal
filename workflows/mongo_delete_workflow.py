# workflows/mongo_delete_workflow.py
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List

from temporalio import workflow


@workflow.defn(name="MongoDeleteArchivedWorkflow")
class MongoDeleteArchivedWorkflow:
    """
    Deletes archived data from Mongo in a safe, resumable way.

    ✅ SAFETY GATE:
    - For EACH collection, we first check BigQuery deadletter.
    - If deadletter_count > 0 => we SKIP deletion for that collection and mark workflow not-ok.
    """

    @workflow.run
    async def run(
        self,
        mongo_config: Dict[str, Any],
        collections: List[str],
        archive_end_ts: str,
        date_field: str = "updatedAt",
        batch_limit: int = 2000,
        continue_every: int = 200,
    ) -> Dict[str, Any]:
        db = str(mongo_config["db"])

        total_deleted = 0
        iterations = 0

        blocked: List[Dict[str, Any]] = []
        deleted_by_collection: List[Dict[str, Any]] = []

        for c in collections:
            # ----------------------------
            # ✅ Deadletter gate
            # ----------------------------
            dl: Dict[str, Any] = await workflow.execute_activity(
                "get_deadletter_count_for_collection",
                args=(c,),
                start_to_close_timeout=timedelta(minutes=2),
            )

            dead_cnt = int(dl.get("deadletter_count", 0) or 0)
            if dead_cnt > 0:
                workflow.logger.error(
                    "BLOCKING delete for collection=%s because deadletter_count=%d",
                    c,
                    dead_cnt,
                )
                blocked.append(
                    {
                        "collection": c,
                        "deadletter_count": dead_cnt,
                        "deadletter_table_fq": dl.get("deadletter_table_fq"),
                        "note": "Delete blocked: deadletter rows exist for this collection. Fix deadletter then retry.",
                    }
                )
                continue

            workflow.logger.info("Deleting collection=%s docs where %s < %s", c, date_field, archive_end_ts)

            col_deleted = 0

            while True:
                res: Dict[str, Any] = await workflow.execute_activity(
                    "delete_mongo_archived_batch",
                    args=(c, db, archive_end_ts, date_field, batch_limit),
                    start_to_close_timeout=timedelta(minutes=10),
                    heartbeat_timeout=timedelta(minutes=2),
                )

                deleted = int(res.get("deleted", 0) or 0)
                col_deleted += deleted
                total_deleted += deleted
                iterations += 1

                if deleted == 0:
                    break

                if iterations % int(continue_every) == 0:
                    workflow.continue_as_new(
                        mongo_config,
                        collections,
                        archive_end_ts,
                        date_field,
                        batch_limit,
                        continue_every,
                    )

            deleted_by_collection.append({"collection": c, "deleted": col_deleted})

        ok = len(blocked) == 0

        return {
            "ok": ok,
            "archive_end_ts": archive_end_ts,
            "date_field": date_field,
            "collections": len(collections),
            "total_deleted": total_deleted,
            "deleted_by_collection": deleted_by_collection,
            "blocked_collections": blocked,
        }
