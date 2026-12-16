# workflows/mongo_to_bq_staging_workflow.py
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from temporalio import workflow
from temporalio.common import RetryPolicy

from common.cutoff import CUTOFF, compute_archive_end_ts


def _prev_month(year: int, month: int) -> Tuple[int, int]:
    month -= 1
    if month == 0:
        return year - 1, 12
    return year, month


@dataclass
class BackfillState:
    # config-ish
    archive_end_ts: str
    date_field: str
    collections: List[str]

    # pointers
    coll_idx: int = 0
    year: int = 0
    month: int = 0

    # per-collection earliest (cached)
    earliest_map: Dict[str, Optional[Tuple[int, int]]] = None

    # counters
    months_done: int = 0
    empty_collections: int = 0
    total_loaded_rows: int = 0

    # safety for history
    ops_since_continue: int = 0


@workflow.defn(name="MongoToBqStagingWorkflow")
class MongoToBqStagingWorkflow:
    """
    Old-data backfill into BigQuery staging (direct, no GCS).

    Loads month-by-month per collection for window < now - CUTOFF.
    Uses ContinueAsNew to cap workflow history.
    """

    @workflow.run
    async def run(self, state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        # -------------------------
        # bootstrap or restore state
        # -------------------------
        if state:
            st = BackfillState(**state)
        else:
            config: Dict[str, Any] = await workflow.execute_activity(
                "build_mongo_config",
                args=(),
                start_to_close_timeout=timedelta(seconds=30),
            )
            if not isinstance(config, dict):
                raise RuntimeError(f"build_mongo_config returned invalid type: {type(config)}")

            date_field = str(config.get("date_field", "updatedAt"))

            now = workflow.now()
            archive_end_ts = compute_archive_end_ts(now, CUTOFF)
            archive_end_dt = datetime.fromisoformat(archive_end_ts.replace("Z", "+00:00")).replace(tzinfo=None)
            start_year, start_month = archive_end_dt.year, archive_end_dt.month

            collections: List[str] = await workflow.execute_activity(
                "list_mongo_collections",
                args=(config,),
                start_to_close_timeout=timedelta(minutes=2),
            )

            include_raw = str(config.get("collection_include") or "")
            exclude_raw = str(config.get("collection_exclude") or "")
            include = {c.strip() for c in include_raw.split(",") if c.strip()}
            exclude = {c.strip() for c in exclude_raw.split(",") if c.strip()}

            if include:
                collections = [c for c in collections if c in include]
            if exclude:
                collections = [c for c in collections if c not in exclude]

            if not collections:
                return {
                    "ok": True,
                    "mode": "direct_to_bq_staging",
                    "archive_end_ts": archive_end_ts,
                    "cutoff": str(CUTOFF),
                    "date_field": date_field,
                    "collections": 0,
                    "empty_collections": 0,
                    "total_loaded_rows": 0,
                    "note": "No collections selected after include/exclude filtering",
                }

            st = BackfillState(
                archive_end_ts=archive_end_ts,
                date_field=date_field,
                collections=collections,
                coll_idx=0,
                year=start_year,
                month=start_month,
                earliest_map={},
                months_done=0,
                empty_collections=0,
                total_loaded_rows=0,
                ops_since_continue=0,
            )

        # refresh config each run (safe env read)
        config: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            args=(),
            start_to_close_timeout=timedelta(seconds=30),
        )
        if not isinstance(config, dict):
            raise RuntimeError(f"build_mongo_config returned invalid type: {type(config)}")

        # archive_end_dt (naive)
        archive_end_dt = datetime.fromisoformat(st.archive_end_ts.replace("Z", "+00:00")).replace(tzinfo=None)
        start_year, start_month = archive_end_dt.year, archive_end_dt.month

        # optional max months per collection
        max_months: Optional[int] = None
        try:
            if config.get("max_months"):
                max_months = int(config["max_months"])
        except Exception:
            max_months = None

        stage_retry = RetryPolicy(
            initial_interval=timedelta(seconds=2),
            maximum_interval=timedelta(minutes=2),
            maximum_attempts=5,
        )

        # -------------------------
        # main loop
        # -------------------------
        while st.coll_idx < len(st.collections):
            coll = st.collections[st.coll_idx]
            coll_cfg = {**config, "collection": coll}

            # cache earliest month per collection
            if coll not in st.earliest_map:
                earliest_str = await workflow.execute_activity(
                    "get_earliest_doc_date",
                    args=(coll_cfg,),
                    start_to_close_timeout=timedelta(minutes=2),
                )
                if not earliest_str:
                    st.earliest_map[coll] = None
                else:
                    earliest_dt = datetime.fromisoformat(earliest_str)  # naive
                    st.earliest_map[coll] = (earliest_dt.year, earliest_dt.month)

            earliest_ym = st.earliest_map.get(coll)
            if earliest_ym is None:
                st.empty_collections += 1
                # move to next collection
                st.coll_idx += 1
                st.year, st.month = start_year, start_month
                continue

            earliest_y, earliest_m = earliest_ym

            # stop condition for this collection
            if (st.year < earliest_y) or (st.year == earliest_y and st.month < earliest_m):
                st.coll_idx += 1
                st.year, st.month = start_year, start_month
                continue

            # enforce max months per collection (approx via months_done counter)
            if max_months is not None and st.months_done >= max_months * len(st.collections):
                # global cap (simple guard)
                break

            # month boundaries
            m_start = datetime(st.year, st.month, 1)
            m_end = datetime(st.year + 1, 1, 1) if st.month == 12 else datetime(st.year, st.month + 1, 1)

            # cap cutoff month end to archive_end
            if st.year == start_year and st.month == start_month and archive_end_dt < m_end:
                m_end = archive_end_dt

            start_ts = m_start.replace(microsecond=0).isoformat() + "Z"
            end_ts = m_end.replace(microsecond=0).isoformat() + "Z"

            res: Dict[str, Any] = await workflow.execute_activity(
                "mongo_month_to_bq_staging",
                args=(st.year, st.month, coll_cfg, start_ts, end_ts),
                start_to_close_timeout=timedelta(minutes=30),
                schedule_to_close_timeout=timedelta(minutes=60),
                retry_policy=stage_retry,
            )

            # IMPORTANT: res MUST be JSON-safe (fix is in the activity)
            st.months_done += 1
            st.ops_since_continue += 1
            st.total_loaded_rows += int(res.get("bq_loaded", 0) or 0)

            # prev month
            st.year, st.month = _prev_month(st.year, st.month)

            # continue-as-new to prevent massive history
            if st.ops_since_continue >= 50:
                st.ops_since_continue = 0
                raise workflow.ContinueAsNew(asdict(st))

        return {
            "ok": True,
            "mode": "direct_to_bq_staging",
            "archive_end_ts": st.archive_end_ts,
            "cutoff": str(CUTOFF),
            "date_field": st.date_field,
            "collections": len(st.collections),
            "empty_collections": st.empty_collections,
            "months_done": st.months_done,
            "total_loaded_rows": st.total_loaded_rows,
        }
