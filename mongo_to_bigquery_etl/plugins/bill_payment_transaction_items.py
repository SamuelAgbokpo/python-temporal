import json
from datetime import datetime
from typing import Any, Dict

from mongo_to_bigquery_etl.plugins.base import CollectionSpec
from mongo_to_bigquery_etl.utils import json_default, parse_dt, to_decimal


RAW_SCHEMA = [
    ("mongo_id", "STRING"),
    ("transaction_id", "STRING"),
    ("status", "STRING"),
    ("service", "STRING"),
    ("util", "STRING"),
    ("platform", "STRING"),
    ("provider", "STRING"),
    ("api_used", "STRING"),
    ("environment", "STRING"),
    ("category", "STRING"),
    ("payment_method", "STRING"),
    ("merchant_id", "STRING"),
    ("user_id", "STRING"),
    ("receiver", "STRING"),
    ("amount", "NUMERIC"),
    ("actual_amount", "NUMERIC"),
    ("amount_charged", "NUMERIC"),
    ("amount_dispense", "NUMERIC"),
    ("commission_paid", "NUMERIC"),
    ("created_at", "TIMESTAMP"),
    ("updated_at", "TIMESTAMP"),
    ("date_created", "TIMESTAMP"),
    ("date_completed", "TIMESTAMP"),
    ("source_updated_at", "TIMESTAMP"),
    ("ingested_at", "TIMESTAMP"),
    ("batch_id", "STRING"),
    ("source_doc", "STRING"),
]


class BillPaymentTransactionItemsPlugin:
    def __init__(self, collection_name: str = "bill_payment_transaction_items") -> None:
        self.spec = CollectionSpec(
            collection_name=collection_name,
            merge_key="mongo_id",
            raw_schema=RAW_SCHEMA,
            curated_schema=[f for f in RAW_SCHEMA if f[0] != "batch_id"],
            clustering_fields=["merchant_id"],
            mongo_date_field="date_completed",
        )

    def normalize_doc(self, doc: Dict[str, Any], batch_id: str, ingested_at: datetime) -> Dict[str, Any]:
        created_at = parse_dt(doc.get("createdAt"))
        updated_at = parse_dt(doc.get("updatedAt"))
        date_created = parse_dt(doc.get("date_created"))
        date_completed = parse_dt(doc.get("date_completed"))
        date_modified = parse_dt(doc.get("date_modified"))

        source_updated_at = max(
            [d for d in [updated_at, created_at, date_modified, date_created] if d is not None],
            default=ingested_at,
        )

        return {
            "mongo_id": str(doc.get("_id")) if doc.get("_id") is not None else None,
            "transaction_id": str(doc.get("transaction_id")) if doc.get("transaction_id") is not None else None,
            "status": doc.get("status"),
            "service": doc.get("service"),
            "util": doc.get("util"),
            "platform": doc.get("platform"),
            "provider": doc.get("provider"),
            "api_used": doc.get("api_used"),
            "environment": doc.get("environment"),
            "category": doc.get("category"),
            "payment_method": doc.get("payment_method"),
            "merchant_id": str(doc.get("merchant_id")) if doc.get("merchant_id") is not None else None,
            "user_id": str(doc.get("user_id")) if doc.get("user_id") is not None else None,
            "receiver": str(doc.get("receiver")) if doc.get("receiver") is not None else None,
            "amount": to_decimal(doc.get("amount")),
            "actual_amount": to_decimal(doc.get("actual_amount")),
            "amount_charged": to_decimal(doc.get("amount_charged")),
            "amount_dispense": to_decimal(doc.get("amount_dispense")),
            "commission_paid": to_decimal(doc.get("commission_paid")),
            "created_at": created_at.isoformat() if created_at else None,
            "updated_at": updated_at.isoformat() if updated_at else None,
            "date_created": date_created.isoformat() if date_created else None,
            "date_completed": date_completed.isoformat() if date_completed else None,
            "source_updated_at": source_updated_at.isoformat(),
            "ingested_at": ingested_at.isoformat(),
            "batch_id": batch_id,
            "source_doc": json.dumps(doc, default=json_default, ensure_ascii=True),
        }
