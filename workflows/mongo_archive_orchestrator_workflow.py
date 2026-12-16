# workflows/mongo_archive_orchestrator_workflow.py
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from temporalio import workflow
from temporalio.common import RetryPolicy

from common.cutoff import CUTOFF, compute_archive_end_ts

def sanitize_base_name(collection: str) -> str:
    import re
    name = (collection or "").lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    if not re.match(r"^[a-zA-Z_]", name):
        name = f"t_{name}"
    return name

def _prev_month(year: int, month: int) -> Tuple[int, int]:
    month -= 1
    if month == 0:
        return year - 1, 12
    return year, month

@dataclass
class OrchestratorState:
    archive_end_ts: str
    cutoff: str
    date_field: str
    time_field: str
    db: str
    collections_raw: List[str]

    coll_idx: int = 0
    year: int = 0
    month: int = 0

    earliest_map: Dict[str, Optional[Tuple[int, int]]] = None
    staged_raw: List[str] = None
    loaded_map: Dict[str, bool] = None

    months_processed: int = 0
    rows_loaded_total: int = 0
    ops_since_continue: int = 0

@workflow.defn(name="MongoArchiveOrchestratorWorkflow")
class MongoArchiveOrchestratorWorkflow:
    @workflow.run
    async def run(self, state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if state:
            st = OrchestratorState(**state)
        else:
            cfg: Dict[str, Any] = await workflow.execute_activity(
                "build_mongo_config",
                args=(),
                start_to_close_timeout=timedelta(seconds=30),
            )
            if not isinstance(cfg, dict):
                raise RuntimeError(f"build_mongo_config returned invalid type: {type(cfg)}")

            date_field = str(cfg.get("date_field") or "updatedAt")
            time_field = str(cfg.get("time_field") or "") or date_field

            db = str(cfg.get("db") or "")
            if not db:
                raise RuntimeError("build_mongo_config must return db")

            now = workflow.now()
            archive_end_ts = compute_archive_end_ts(now, CUTOFF)

            collections_all: List[str] = await workflow.execute_activity(
                "list_mongo_collections",
                args=(cfg,),
                start_to_close_timeout=timedelta(minutes=2),
            )
            if not isinstance(collections_all, list):
                raise RuntimeError(f"list_mongo_collections returned invalid type: {type(collections_all)}")

            include_raw = str(cfg.get("collection_include") or "")
            exclude_raw = str(cfg.get("collection_exclude") or "")
            include = {c.strip() for c in include_raw.split(",") if c.strip()}
            exclude = {c.strip() for c in exclude_raw.split(",") if c.strip()}

            collections = collections_all
            if include:
                collections = [c for c in collections if c in include]
            if exclude:
                collections = [c for c in collections if c not in exclude]

            if not collections:
                return {"ok": True, "reason": "No collections selected", "archive_end_ts": archive_end_ts, "cutoff": str(CUTOFF)}

            ae_dt = datetime.fromisoformat(archive_end_ts.replace("Z", "+00:00")).replace(tzinfo=None)

            st = OrchestratorState(
                archive_end_ts=archive_end_ts,
                cutoff=str(CUTOFF),
                date_field=date_field,
                time_field=time_field,
                db=db,
                collections_raw=collections,
                coll_idx=0,
                year=ae_dt.year,
                month=ae_dt.month,
                earliest_map={},
                staged_raw=[],
                loaded_map={},
                months_processed=0,
                rows_loaded_total=0,
                ops_since_continue=0,
            )

        cfg: Dict[str, Any] = await workflow.execute_activity(
            "build_mongo_config",
            args=(),
            start_to_close_timeout=timedelta(seconds=30),
        )
        if not isinstance(cfg, dict):
            raise RuntimeError(f"build_mongo_config returned invalid type: {type(cfg)}")

        ae_dt = datetime.fromisoformat(st.archive_end_ts.replace("Z", "+00:00")).replace(tzinfo=None)
        start_year, start_month = ae_dt.year, ae_dt.month

        stage_retry = RetryPolicy(
            initial_interval=timedelta(seconds=2),
            maximum_interval=timedelta(minutes=2),
            maximum_attempts=5,
        )

        while st.coll_idx < len(st.collections_raw):
            raw_coll = st.collections_raw[st.coll_idx]

            if raw_coll not in st.earliest_map:
                coll_cfg = {**cfg, "collection": raw_coll}
                earliest_str = await workflow.execute_activity(
                    "get_earliest_doc_date",
                    args=(coll_cfg,),
                    start_to_close_timeout=timedelta(minutes=2),
                )
                if not earliest_str:
                    st.earliest_map[raw_coll] = None
                else:
                    earliest_dt = datetime.fromisoformat(earliest_str)
                    st.earliest_map[raw_coll] = (earliest_dt.year, earliest_dt.month)

            earliest_ym = st.earliest_map.get(raw_coll)
            if earliest_ym is None:
                workflow.logger.info("Skipping empty/no-date collection=%s", raw_coll)
                st.coll_idx += 1
                st.year, st.month = start_year, start_month
                continue

            earliest_y, earliest_m = earliest_ym

            if (st.year < earliest_y) or (st.year == earliest_y and st.month < earliest_m):
                workflow.logger.info("Staging done for collection=%s", raw_coll)
                if st.loaded_map.get(raw_coll, False) and raw_coll not in st.staged_raw:
                    st.staged_raw.append(raw_coll)
                st.coll_idx += 1
                st.year, st.month = start_year, start_month
                continue

            m_start = datetime(st.year, st.month, 1)
            m_end = datetime(st.year + 1, 1, 1) if st.month == 12 else datetime(st.year, st.month + 1, 1)

            if st.year == start_year and st.month == start_month and ae_dt < m_end:
                m_end = ae_dt

            start_ts = m_start.replace(microsecond=0).isoformat() + "Z"
            end_ts = m_end.replace(microsecond=0).isoformat() + "Z"

            coll_cfg = {**cfg, "collection": raw_coll}

            res: Dict[str, Any] = await workflow.execute_activity(
                "mongo_month_to_bq_staging",
                args=(st.year, st.month, coll_cfg, start_ts, end_ts),
                start_to_close_timeout=timedelta(minutes=30),
                schedule_to_close_timeout=timedelta(minutes=60),
                retry_policy=stage_retry,
            )

            st.months_processed += 1
            st.ops_since_continue += 1
            st.rows_loaded_total += int(res.get("bq_loaded", 0) or 0)

            if int(res.get("mongo_count", 0) or 0) > 0 or int(res.get("bq_loaded", 0) or 0) > 0:
                st.loaded_map[raw_coll] = True

            st.year, st.month = _prev_month(st.year, st.month)

            if st.ops_since_continue >= 50:
                st.ops_since_continue = 0
                raise workflow.ContinueAsNew(asdict(st))

        targets_raw = [c for c in (st.staged_raw or []) if st.loaded_map.get(c, False)]
        if not targets_raw:
            return {
                "ok": True,
                "stage": "nothing_to_do",
                "reason": "No collections had eligible archived rows.",
                "archive_end_ts": st.archive_end_ts,
                "cutoff": st.cutoff,
                "months_processed": st.months_processed,
                "rows_loaded_total": st.rows_loaded_total,
            }

        for raw_coll in targets_raw:
            bq_coll = sanitize_base_name(raw_coll)
            await workflow.execute_activity(
                "compact_staging_collection_latest",
                args=(bq_coll,),
                start_to_close_timeout=timedelta(minutes=60),
                schedule_to_close_timeout=timedelta(minutes=90),
            )
            st.ops_since_continue += 1
            if st.ops_since_continue >= 50:
                st.ops_since_continue = 0
                raise workflow.ContinueAsNew(asdict(st))

        validate_res: Dict[str, Any] = await workflow.execute_activity(
            "validate_mongo_vs_bq_counts",
            args=(
                cfg,
                targets_raw,
                "1970-01-01T00:00:00Z",
                st.archive_end_ts,
                st.date_field,
                st.time_field,
            ),
            start_to_close_timeout=timedelta(minutes=30),
            schedule_to_close_timeout=timedelta(minutes=60),
        )

        if not bool(validate_res.get("ok", False)):
            return {"ok": False, "stage": "validate_failed", "validated": validate_res, "archive_end_ts": st.archive_end_ts}

        for raw_coll in targets_raw:
            while True:
                del_res: Dict[str, Any] = await workflow.execute_activity(
                    "delete_mongo_archived_batch",
                    args=(raw_coll, st.db, st.archive_end_ts, st.date_field, 2000),
                    start_to_close_timeout=timedelta(minutes=10),
                    schedule_to_close_timeout=timedelta(minutes=20),
                    heartbeat_timeout=timedelta(seconds=30),
                )
                deleted = int(del_res.get("deleted", 0) or 0)
                done = bool(del_res.get("done", False))
                if done or deleted == 0:
                    break

                st.ops_since_continue += 1
                if st.ops_since_continue >= 50:
                    st.ops_since_continue = 0
                    raise workflow.ContinueAsNew(asdict(st))

        return {
            "ok": True,
            "archive_end_ts": st.archive_end_ts,
            "cutoff": st.cutoff,
            "date_field": st.date_field,
            "time_field": st.time_field,
            "collections_processed_list": targets_raw,
            "months_processed": st.months_processed,
            "rows_loaded_total": st.rows_loaded_total,
            "validated": validate_res,
        }
