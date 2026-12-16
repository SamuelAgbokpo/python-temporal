import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Tuple

from pymongo import MongoClient

from mongo_to_bigquery_etl.bigquery_repo import BigQueryRepo
from mongo_to_bigquery_etl.config import AppConfig
from mongo_to_bigquery_etl.extractor import MongoExtractor
from mongo_to_bigquery_etl.merge import CuratedMerger
from mongo_to_bigquery_etl.plugins.registry import get_plugin
from mongo_to_bigquery_etl.utils import utc_now


logger = logging.getLogger(__name__)


class SyncService:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.plugin = get_plugin(config.mongo_collection)
        self.mongo_client = MongoClient(config.mongo_uri)
        self.collection = self.mongo_client[config.mongo_db][config.mongo_collection]
        self.extractor = MongoExtractor(self.collection)
        self.bq_repo = BigQueryRepo(config, self.plugin)
        self.merger = CuratedMerger(config, self.bq_repo.client, self.plugin)

    def run_sync(self, mode: str, days: int, batch_size: int) -> Tuple[str, int, datetime, datetime]:
        logger.info(
            "Starting sync",
            extra={
                "mode": mode,
                "collection": self.config.mongo_collection,
                "batch_size": batch_size,
                "days": days,
            },
        )

        logger.info("Ensuring BigQuery tables", extra={"collection": self.config.mongo_collection})
        self.bq_repo.ensure_tables()
        logger.info("BigQuery tables ready", extra={"collection": self.config.mongo_collection})

        end_ts = utc_now()
        if mode == "backfill":
            start_ts = end_ts - timedelta(days=days)
        else:
            previous = self.bq_repo.get_last_watermark()
            if previous is None:
                start_ts = end_ts - timedelta(days=days)
            else:
                start_ts = previous - timedelta(minutes=self.config.incremental_safety_lag_minutes)

        logger.info(
            "Extraction window set",
            extra={
                "collection": self.config.mongo_collection,
                "window_start": start_ts.isoformat(),
                "window_end": end_ts.isoformat(),
                "date_field": self.plugin.spec.mongo_date_field,
                "hint": self.plugin.spec.mongo_query_hint,
            },
        )

        batch_id = str(uuid.uuid4())
        ingested_at = utc_now()
        total = 0
        batch_num = 0
        extraction_start = time.time()

        logger.info(
            "Starting MongoDB extraction",
            extra={"collection": self.config.mongo_collection, "batch_id": batch_id},
        )

        for docs in self.extractor.extract_in_batches(
            start_ts=start_ts,
            end_ts=end_ts,
            batch_size=batch_size,
            date_field=self.plugin.spec.mongo_date_field,
            hint=self.plugin.spec.mongo_query_hint,
        ):
            rows = [self.plugin.normalize_doc(doc=d, batch_id=batch_id, ingested_at=ingested_at) for d in docs]
            self.bq_repo.load_raw_rows(rows)
            total += len(rows)
            batch_num += 1

            if batch_num % 10 == 0 or batch_num == 1:
                elapsed = round(time.time() - extraction_start, 1)
                logger.info(
                    "Extraction progress",
                    extra={
                        "collection": self.config.mongo_collection,
                        "batch_num": batch_num,
                        "total_records_so_far": total,
                        "elapsed_seconds": elapsed,
                    },
                )

        logger.info(
            "MongoDB extraction complete",
            extra={
                "collection": self.config.mongo_collection,
                "total_batches": batch_num,
                "total_records": total,
                "elapsed_seconds": round(time.time() - extraction_start, 1),
            },
        )

        if mode == "backfill" and total == 0:
            logger.info(
                "No rows in date-window — running full-scan fallback",
                extra={"collection": self.config.mongo_collection, "batch_id": batch_id},
            )
            for docs in self.extractor.extract_full_scan_in_batches(batch_size=batch_size):
                rows = [self.plugin.normalize_doc(doc=d, batch_id=batch_id, ingested_at=ingested_at) for d in docs]
                self.bq_repo.load_raw_rows(rows)
                total += len(rows)

        if total > 0:
            logger.info(
                "Starting BigQuery merge",
                extra={"collection": self.config.mongo_collection, "records_to_merge": total},
            )
            self.merger.merge_batch(batch_id)
            logger.info(
                "BigQuery merge complete",
                extra={"collection": self.config.mongo_collection},
            )
        else:
            logger.info(
                "No records to merge — skipping",
                extra={"collection": self.config.mongo_collection},
            )

        self.bq_repo.write_watermark(watermark_ts=end_ts, batch_id=batch_id)
        logger.info(
            "Sync completed",
            extra={
                "collection": self.config.mongo_collection,
                "batch_id": batch_id,
                "rows_synced": total,
                "window_start": start_ts.isoformat(),
                "window_end": end_ts.isoformat(),
            },
        )
        return batch_id, total, start_ts, end_ts
