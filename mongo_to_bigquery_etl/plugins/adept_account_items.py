# Plugin for normalizing Adept account items data from MongoDB to BigQuery.
import json
from datetime import datetime
from typing import Any, Dict

from mongo_to_bigquery_etl.plugins.base import CollectionSpec
from mongo_to_bigquery_etl.utils import json_default, parse_dt, to_decimal


RAW_SCHEMA = [
    ("mongo_id", "STRING"),
    ("user_id", "STRING"),
    ("reference", "STRING"),
    ("provider", "STRING"),
    ("type", "STRING"),
    ("adept_services", "STRING"),
    ("service_types", "STRING"),
    ("generated_by", "STRING"),
    ("first_name", "STRING"),
    ("last_name", "STRING"),
    ("business_name", "STRING"),
    ("region_name", "STRING"),
    ("region_id", "STRING"),
    ("sales_point_id", "STRING"),
    ("sales_point_name", "STRING"),
    ("terminal_id", "STRING"),
    ("terminal_serial_number", "STRING"),
    ("notification_phone_number", "STRING"),
    ("notification_email", "STRING"),
    ("receiver", "STRING"),
    ("request_url", "STRING"),
    ("bank_name", "STRING"),
    ("account_name", "STRING"),
    ("account_number", "STRING"),
    ("transaction_limit", "STRING"),
    ("temporary_transaction_limit", "STRING"),
    ("is_verified", "BOOL"),
    ("daily_total_sales", "NUMERIC"),
    ("created_at", "TIMESTAMP"),
    ("updated_at", "TIMESTAMP"),
    ("last_remittance_at", "TIMESTAMP"),
    ("limit_last_requested", "TIMESTAMP"),
    ("source_updated_at", "TIMESTAMP"),
    ("ingested_at", "TIMESTAMP"),
    ("batch_id", "STRING"),
    ("source_doc", "STRING"),
]


class AdeptAccountItemsPlugin:
    def __init__(self) -> None:
        self.spec = CollectionSpec(
            collection_name="adept_account_items",
            merge_key="mongo_id",
            raw_schema=RAW_SCHEMA,
            curated_schema=[field for field in RAW_SCHEMA if field[0] != "batch_id"],
        )

    def normalize_doc(self, doc: Dict[str, Any], batch_id: str, ingested_at: datetime) -> Dict[str, Any]:
        created_at = parse_dt(doc.get("created_at")) or parse_dt(doc.get("createdAt"))
        updated_at = parse_dt(doc.get("updated_at")) or parse_dt(doc.get("updatedAt"))
        last_remittance_at = parse_dt(doc.get("last_remittance_at"))
        limit_last_requested = parse_dt(doc.get("limit_last_requested"))

        source_updated_at = max(
            [d for d in [updated_at, created_at, last_remittance_at, limit_last_requested] if d is not None],
            default=ingested_at,
        )

        return {
            "mongo_id": str(doc.get("_id")) if doc.get("_id") is not None else None,
            "user_id": str(doc.get("user_id")) if doc.get("user_id") is not None else None,
            "reference": str(doc.get("reference")) if doc.get("reference") is not None else None,
            "provider": doc.get("provider"),
            "type": doc.get("type"),
            "adept_services": doc.get("adept_services"),
            "service_types": doc.get("service_types"),
            "generated_by": doc.get("generated_by"),
            "first_name": doc.get("first_name"),
            "last_name": doc.get("last_name"),
            "business_name": doc.get("business_name"),
            "region_name": doc.get("region_name"),
            "region_id": str(doc.get("region_id")) if doc.get("region_id") is not None else None,
            "sales_point_id": str(doc.get("sales_point_id")) if doc.get("sales_point_id") is not None else None,
            "sales_point_name": doc.get("sales_point_name"),
            "terminal_id": str(doc.get("terminal_id")) if doc.get("terminal_id") is not None else None,
            "terminal_serial_number": str(doc.get("terminal_serial_number")) if doc.get("terminal_serial_number") is not None else None,
            "notification_phone_number": str(doc.get("notification_phone_number")) if doc.get("notification_phone_number") is not None else None,
            "notification_email": doc.get("notification_email"),
            "receiver": str(doc.get("receiver")) if doc.get("receiver") is not None else None,
            "request_url": doc.get("request_url"),
            "bank_name": doc.get("bank_name"),
            "account_name": doc.get("account_name"),
            "account_number": str(doc.get("account_number")) if doc.get("account_number") is not None else None,
            "transaction_limit": str(doc.get("transaction_limit")) if doc.get("transaction_limit") is not None else None,
            "temporary_transaction_limit": str(doc.get("temporary_transaction_limit")) if doc.get("temporary_transaction_limit") is not None else None,
            "is_verified": bool(doc.get("is_verified")) if doc.get("is_verified") is not None else None,
            "daily_total_sales": to_decimal(doc.get("daily_total_sales")),
            "created_at": created_at.isoformat() if created_at else None,
            "updated_at": updated_at.isoformat() if updated_at else None,
            "last_remittance_at": last_remittance_at.isoformat() if last_remittance_at else None,
            "limit_last_requested": limit_last_requested.isoformat() if limit_last_requested else None,
            "source_updated_at": source_updated_at.isoformat(),
            "ingested_at": ingested_at.isoformat(),
            "batch_id": batch_id,
            "source_doc": json.dumps(doc, default=json_default, ensure_ascii=True),
        }
