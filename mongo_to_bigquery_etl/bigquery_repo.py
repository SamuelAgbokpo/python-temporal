import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from google.cloud import bigquery
from google.api_core.exceptions import NotFound

from mongo_to_bigquery_etl.config import AppConfig
from mongo_to_bigquery_etl.plugins.base import CollectionPlugin
from mongo_to_bigquery_etl.utils import utc_now


logger = logging.getLogger(__name__)


class BigQueryRepo:
    def __init__(self, config: AppConfig, plugin: CollectionPlugin) -> None:
        self.config = config
        self.plugin = plugin
        self.client = bigquery.Client(project=config.gcp_project_id)

    def ensure_tables(self) -> None:
        self._ensure_dataset_exists()

        raw_schema = [bigquery.SchemaField(name, field_type) for name, field_type in self.plugin.spec.raw_schema]
        curated_schema = [
            bigquery.SchemaField(name, field_type)
            for name, field_type in self.plugin.spec.curated_schema
        ]
        state_schema = [
            bigquery.SchemaField("pipeline_name", "STRING"),
            bigquery.SchemaField("watermark_ts", "TIMESTAMP"),
            bigquery.SchemaField("batch_id", "STRING"),
            bigquery.SchemaField("updated_at", "TIMESTAMP"),
        ]

        self._create_or_evolve_table(
            self.config.raw_table_id,
            raw_schema,
            partition_field="ingested_at",
        )
        self._create_or_evolve_table(
            self.config.curated_table_id,
            curated_schema,
            partition_field="source_updated_at",
            clustering_fields=self.plugin.spec.clustering_fields or None,
        )
        self._create_or_evolve_table(self.config.state_table_id, state_schema)
        logger.info(
            "Ensured BigQuery tables",
            extra={
                "raw_table": self.config.raw_table_id,
                "curated_table": self.config.curated_table_id,
                "state_table": self.config.state_table_id,
            },
        )

    def _ensure_dataset_exists(self) -> None:
        dataset_id = f"{self.config.gcp_project_id}.{self.config.bq_dataset}"
        try:
            self.client.get_dataset(dataset_id)
            return
        except NotFound:
            pass

        dataset = bigquery.Dataset(dataset_id)
        self.client.create_dataset(dataset, exists_ok=True)
        logger.info("Created dataset", extra={"dataset": dataset_id})

    def _create_or_evolve_table(
        self,
        table_id: str,
        schema: List[bigquery.SchemaField],
        partition_field: Optional[str] = None,
        clustering_fields: Optional[List[str]] = None,
    ) -> None:
        try:
            existing_table = self.client.get_table(table_id)
        except Exception:
            existing_table = None

        if existing_table is None:
            table = bigquery.Table(table_id, schema=schema)
            if partition_field:
                table.time_partitioning = bigquery.TimePartitioning(field=partition_field)
            if clustering_fields:
                table.clustering_fields = clustering_fields
            self.client.create_table(table)
            logger.info("Created table", extra={"table": table_id})
            return

        self._evolve_schema(existing_table, schema)

    def _evolve_schema(
        self,
        existing_table: bigquery.Table,
        desired_schema: List[bigquery.SchemaField],
    ) -> None:
        existing_columns = {field.name.lower() for field in existing_table.schema}
        new_fields = [f for f in desired_schema if f.name.lower() not in existing_columns]

        if not new_fields:
            return

        updated_schema = list(existing_table.schema) + new_fields
        existing_table.schema = updated_schema
        self.client.update_table(existing_table, ["schema"])
        logger.info(
            "Evolved table schema — added columns",
            extra={
                "table": existing_table.full_table_id,
                "new_columns": [f.name for f in new_fields],
            },
        )

    def get_last_watermark(self) -> Optional[datetime]:
        sql = f"""
        SELECT watermark_ts
        FROM `{self.config.state_table_id}`
        WHERE pipeline_name = @pipeline_name
        ORDER BY updated_at DESC
        LIMIT 1
        """
        query_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("pipeline_name", "STRING", self.config.pipeline_name)
            ]
        )
        rows = list(self.client.query(sql, job_config=query_config).result())
        return rows[0]["watermark_ts"] if rows else None

    def write_watermark(self, watermark_ts: datetime, batch_id: str) -> None:
        rows = [
            {
                "pipeline_name": self.config.pipeline_name,
                "watermark_ts": watermark_ts.isoformat(),
                "batch_id": batch_id,
                "updated_at": utc_now().isoformat(),
            }
        ]
        self.client.insert_rows_json(self.config.state_table_id, rows)
        logger.info("Updated watermark", extra={"batch_id": batch_id, "watermark_ts": watermark_ts.isoformat()})

    def load_raw_rows(self, rows: List[Dict[str, Any]]) -> None:
        if not rows:
            return
        job_config = bigquery.LoadJobConfig(write_disposition="WRITE_APPEND")
        job = self.client.load_table_from_json(rows, self.config.raw_table_id, job_config=job_config)
        job.result()
        logger.info("Loaded raw rows", extra={"row_count": len(rows), "table": self.config.raw_table_id})
