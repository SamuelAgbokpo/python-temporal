# workflows/repair_and_validate_workflow.py
from __future__ import annotations

from datetime import timedelta
from typing import Dict, List, Optional

from temporalio import workflow

from common.cutoff import compute_cutoff_window, CUTOFF


def _months_between(start_iso: str, end_iso: str) -> List[Dict[str, int]]:
    """
    Returns list of {"year": YYYY, "month": MM} covering [start,end).
    Pure helper used inside workflow; no external deps.
    """
    # ISO is "YYYY-MM-DDTHH:MM:SSZ"
    sy, sm = int(start_iso[0:4]), int(start_iso[5:7])
    ey, em = int(end_iso[0:4]), int(end_iso[5:7])

    out: List[Dict[str, int]] = []
    y, m = sy, sm
    while (y < ey) or (y == ey and m <= em):
        out.append({"year": y, "month": m})
        m += 1
        if m == 13:
            m = 1
            y += 1
        # safety: stop once we pass end month
        if (y > ey) or (y == ey and m > em):
            break
    return out


@workflow.defn(name="RepairAndValidateWorkflow")
class RepairAndValidateWorkflow:
    """
    Repairs only specified collections for the SAME cutoff window,
    then validates those collections.

    Use this when validation shows small deltas (like apilogs -107).
    """

    @workflow.run
    async def run(
        self,
        collections: Optional[List[str]] = None,
        date_field: str = "updatedAt",
        time_field: str = "updatedAt",
    ) -> Dict[str, object]:
        if not collections:
            return {"ok": False, "error": "No collections provided"}

        start_ts, end_ts = compute_cutoff_window(workflow.now(), CUTOFF)

        mongo_cfg: Dict[str, object] = await workflow.execute_activity(
            "build_mongo_config",
            start_to_close_timeout=timedelta(minutes=5),
        )

        # export needs the collection in config
        months = _months_between(start_ts, end_ts)

        # Step 1: Export (only these collections, only months in window)
        for c in collections:
            cfg = dict(mongo_cfg)
            cfg["collection"] = c
            cfg["date_field"] = date_field
            for mm in months:
                await workflow.execute_activity(
                    "export_mongo_month_to_gcs",
                    args=(mm["year"], mm["month"], cfg),
                    start_to_close_timeout=timedelta(minutes=60),
                )

        # Step 2: Load all parquet in mongo_raw -> staging
        await workflow.execute_activity(
            "load_all_parquet_to_bq_staging",
            start_to_close_timeout=timedelta(minutes=90),
        )

        # Step 3: Merge only the collections
        for c in collections:
            await workflow.execute_activity(
                "merge_collection_from_staging",
                args=(c,),
                start_to_close_timeout=timedelta(minutes=60),
            )

        # Step 4: Validate only these collections
        report: Dict[str, object] = await workflow.execute_activity(
            "validate_mongo_vs_bq_counts",
            args=(collections, mongo_cfg, start_ts, end_ts, date_field, time_field),
            start_to_close_timeout=timedelta(minutes=60),
        )

        return report
