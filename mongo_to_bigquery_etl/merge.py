import logging

from google.cloud import bigquery

from mongo_to_bigquery_etl.config import AppConfig
from mongo_to_bigquery_etl.plugins.base import CollectionPlugin


logger = logging.getLogger(__name__)


class CuratedMerger:
    def __init__(self, config: AppConfig, client: bigquery.Client, plugin: CollectionPlugin) -> None:
        self.config = config
        self.client = client
        self.plugin = plugin

    def build_merge_sql(self) -> str:
        update_set = ",\n          ".join(
            [f"{column} = S.{column}" for column in self.plugin.spec.updatable_columns]
        )
        insert_columns = ",\n          ".join(self.plugin.spec.curated_columns)
        insert_values = ",\n          ".join([f"S.{column}" for column in self.plugin.spec.curated_columns])

        return f"""
        MERGE `{self.config.curated_table_id}` T
        USING (
          SELECT * EXCEPT(rn)
          FROM (
            SELECT
              R.* EXCEPT(batch_id),
              ROW_NUMBER() OVER (
                PARTITION BY R.{self.plugin.spec.merge_key}
                ORDER BY R.source_updated_at DESC, R.ingested_at DESC
              ) AS rn
            FROM `{self.config.raw_table_id}` R
            WHERE R.batch_id = @batch_id
          )
          WHERE rn = 1
        ) S
        ON T.{self.plugin.spec.merge_key} = S.{self.plugin.spec.merge_key}
        WHEN MATCHED THEN UPDATE SET
          {update_set}
        WHEN NOT MATCHED THEN INSERT (
          {insert_columns}
        ) VALUES (
          {insert_values}
        )
        """

    def merge_batch(self, batch_id: str) -> None:
        sql = self.build_merge_sql()
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("batch_id", "STRING", batch_id)
            ]
        )
        self.client.query(sql, job_config=job_config).result()
        logger.info("Merged curated batch", extra={"batch_id": batch_id, "table": self.config.curated_table_id})
