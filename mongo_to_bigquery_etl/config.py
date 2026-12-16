import os
from dataclasses import dataclass, replace
from typing import List

from dotenv import load_dotenv


@dataclass(frozen=True)
class AppConfig:
    mongo_uri: str
    mongo_db: str
    mongo_collection: str
    gcp_project_id: str
    bq_dataset: str
    bq_raw_table: str
    bq_curated_table: str
    bq_state_table: str
    incremental_safety_lag_minutes: int

    @property
    def pipeline_name(self) -> str:
        return f"mongo_to_bq:{self.mongo_db}.{self.mongo_collection}"

    @property
    def raw_table_id(self) -> str:
        return f"{self.gcp_project_id}.{self.bq_dataset}.{self.bq_raw_table}"

    @property
    def curated_table_id(self) -> str:
        return f"{self.gcp_project_id}.{self.bq_dataset}.{self.bq_curated_table}"

    @property
    def state_table_id(self) -> str:
        return f"{self.gcp_project_id}.{self.bq_dataset}.{self.bq_state_table}"


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Missing required env var: {name}")
    return value


def load_config() -> AppConfig:
    load_dotenv()
    return AppConfig(
        mongo_uri=_required_env("MONGO_URI"),
        mongo_db=_required_env("MONGO_DB"),
        mongo_collection=os.getenv("MONGO_COLLECTION", "bill_payment_transaction_items"),
        gcp_project_id=_required_env("GCP_PROJECT_ID"),
        bq_dataset=_required_env("BQ_DATASET"),
        bq_raw_table=os.getenv("BQ_RAW_TABLE", "bill_payment_transaction_items_raw"),
        bq_curated_table=os.getenv("BQ_CURATED_TABLE", "bill_payment_transaction_items_curated"),
        bq_state_table=os.getenv("BQ_STATE_TABLE", "etl_pipeline_state"),
        incremental_safety_lag_minutes=int(os.getenv("INCREMENTAL_SAFETY_LAG_MINUTES", "10")),
    )


def build_collection_configs(base_config: AppConfig) -> List[AppConfig]:
    candidates = [
        base_config.mongo_collection,
        os.getenv("MONGO_ADEPT_COLLECTION", "").strip(),
        os.getenv("MONGO_CASHIER_COLLECTION", "").strip(),
    ]
    collections: List[str] = []
    for name in candidates:
        if name and name not in collections:
            collections.append(name)

    configs: List[AppConfig] = []
    for collection_name in collections:
        if collection_name == base_config.mongo_collection:
            configs.append(base_config)
            continue

        configs.append(
            replace(
                base_config,
                mongo_collection=collection_name,
                bq_raw_table=f"{collection_name}_raw",
                bq_curated_table=f"{collection_name}_curated",
            )
        )
    return configs
