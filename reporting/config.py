from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv


def _first_non_empty(*keys: str) -> str | None:
    for key in keys:
        value = os.getenv(key)
        if value:
            return value
    return None


@dataclass(frozen=True)
class Settings:
    mongo_uri: str
    mongo_direct_uri: str | None
    mongo_db: str
    mongo_collection: str
    mongo_adept_collection: str
    mongo_cashier_collection: str
    mongo_timeout_ms: int
    mongo_connect_retries: int
    mongo_retry_delay_seconds: float
    report_payment_method: str | None
    user_mgt_host: str | None
    user_mgt_username: str | None
    user_mgt_password: str | None
    user_mgt_dbname: str | None
    user_mgt_port: int | None
    user_mgt_users_table: str | None
    user_mgt_merchants_table: str | None
    postgres_host: str | None
    postgres_port: int | None
    postgres_database: str | None
    postgres_username: str | None
    postgres_password: str | None
    output_file: Path

    @classmethod
    def from_env(cls, env_path: Path, output_file: Path) -> "Settings":
        load_dotenv(dotenv_path=env_path)

        mongo_uri = _first_non_empty(
            "WEEKLY_REPORT_MONGO_URI",
            "WEEKLY_REPORT_MONGODB_URI",
            "MONGO_URI",
            "MONGODB_URI",
        )
        mongo_direct_uri = _first_non_empty(
            "WEEKLY_REPORT_MONGO_DIRECT_URI",
            "MONGO_DIRECT_URI",
        )
        mongo_db = _first_non_empty(
            "WEEKLY_REPORT_MONGO_DB",
            "WEEKLY_REPORT_MONGODB_DATABASE",
            "MONGO_DB",
            "MONGODB_DATABASE",
        )
        mongo_collection = _first_non_empty(
            "WEEKLY_REPORT_MONGO_COLLECTION",
            "WEEKLY_REPORT_MONGODB_COLLECTION",
            "MONGO_COLLECTION",
            "MONGODB_COLLECTION",
        )
        mongo_adept_collection = _first_non_empty(
            "WEEKLY_REPORT_MONGO_ADEPT_COLLECTION",
            "MONGO_ADEPT_COLLECTION",
        ) or "adept_account_items"
        mongo_cashier_collection = _first_non_empty(
            "WEEKLY_REPORT_MONGO_CASHIER_COLLECTION",
            "MONGO_CASHIER_COLLECTION",
        ) or "cashier_remittance_items"
        mongo_timeout_text = _first_non_empty(
            "WEEKLY_REPORT_MONGO_TIMEOUT_MS",
            "MONGO_TIMEOUT_MS",
        )
        mongo_timeout_ms = int(mongo_timeout_text) if mongo_timeout_text else 20000
        mongo_retries_text = _first_non_empty(
            "WEEKLY_REPORT_MONGO_CONNECT_RETRIES",
            "MONGO_CONNECT_RETRIES",
        )
        mongo_retry_delay_text = _first_non_empty(
            "WEEKLY_REPORT_MONGO_RETRY_DELAY_SECONDS",
            "MONGO_RETRY_DELAY_SECONDS",
        )
        mongo_connect_retries = int(mongo_retries_text) if mongo_retries_text else 3
        mongo_retry_delay_seconds = (
            float(mongo_retry_delay_text) if mongo_retry_delay_text else 2.0
        )
        report_payment_method_text = _first_non_empty(
            "WEEKLY_REPORT_PAYMENT_METHOD",
            "REPORT_PAYMENT_METHOD",
        )
        report_payment_method = (
            report_payment_method_text.strip().lower()
            if report_payment_method_text
            else None
        )
        if report_payment_method in {"", "all", "general"}:
            report_payment_method = None

        missing_vars = []
        if not mongo_uri:
            missing_vars.append("MONGO_URI")
        if not mongo_db:
            missing_vars.append("MONGO_DB")
        if not mongo_collection:
            missing_vars.append("MONGO_COLLECTION")

        if missing_vars:
            missing_text = ", ".join(missing_vars)
            raise ValueError(f"Missing required environment variables: {missing_text}")

        user_mgt_host = _first_non_empty("USER_MGT_HOST", "user_mgt_host")
        user_mgt_username = _first_non_empty("USER_MGT_USERNAME", "user_mgt_username")
        user_mgt_password = _first_non_empty("USER_MGT_PASSWORD", "user_mgt_password")
        user_mgt_dbname = _first_non_empty("USER_MGT_DBNAME", "user_mgt_dbname")
        user_mgt_port_text = _first_non_empty("USER_MGT_PORT", "user_mgt_port")
        user_mgt_users_table = _first_non_empty("USER_MGT_USERS", "user_mgt_users")
        user_mgt_merchants_table = _first_non_empty("USER_MGT_MERCHANTS", "user_mgt_merchants")
        user_mgt_port = int(user_mgt_port_text) if user_mgt_port_text else None

        postgres_host = _first_non_empty("POSTGRES_HOST", "postgres_host")
        postgres_port_text = _first_non_empty("POSTGRES_PORT", "postgres_port")
        postgres_database = _first_non_empty("POSTGRES_DATABASE", "postgres_database")
        postgres_username = _first_non_empty("POSTGRES_USERNAME", "postgres_username")
        postgres_password = _first_non_empty("POSTGRES_PASSWORD", "postgres_password")
        postgres_port = int(postgres_port_text) if postgres_port_text else None

        return cls(
            mongo_uri=mongo_uri,
            mongo_direct_uri=mongo_direct_uri,
            mongo_db=mongo_db,
            mongo_collection=mongo_collection,
            mongo_adept_collection=mongo_adept_collection,
            mongo_cashier_collection=mongo_cashier_collection,
            mongo_timeout_ms=mongo_timeout_ms,
            mongo_connect_retries=mongo_connect_retries,
            mongo_retry_delay_seconds=mongo_retry_delay_seconds,
            report_payment_method=report_payment_method,
            user_mgt_host=user_mgt_host,
            user_mgt_username=user_mgt_username,
            user_mgt_password=user_mgt_password,
            user_mgt_dbname=user_mgt_dbname,
            user_mgt_port=user_mgt_port,
            user_mgt_users_table=user_mgt_users_table,
            user_mgt_merchants_table=user_mgt_merchants_table,
            postgres_host=postgres_host,
            postgres_port=postgres_port,
            postgres_database=postgres_database,
            postgres_username=postgres_username,
            postgres_password=postgres_password,
            output_file=output_file,
        )
