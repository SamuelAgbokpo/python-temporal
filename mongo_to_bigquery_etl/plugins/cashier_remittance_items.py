import json
from datetime import datetime
from typing import Any, Dict

from mongo_to_bigquery_etl.plugins.base import CollectionSpec
from mongo_to_bigquery_etl.utils import json_default, parse_dt, to_decimal


RAW_SCHEMA = [
    ("mongo_id", "STRING"),
    ("remittance_id", "STRING"),
    ("cashier_id", "STRING"),
    ("email", "STRING"),
    ("cashier_name", "STRING"),
    ("sales_point", "STRING"),
    ("region", "STRING"),
    ("payment_status", "STRING"),
    ("terminal_id", "STRING"),
    ("phone_number", "STRING"),
    ("transaction_limit", "STRING"),
    ("transaction_count", "INT64"),
    ("total_expected_amount", "NUMERIC"),
    ("total_remitted_amount", "NUMERIC"),
    ("outstanding_balance", "NUMERIC"),
    ("excess_amount", "NUMERIC"),
    ("remittance_date", "TIMESTAMP"),
    ("date_remitted", "TIMESTAMP"),
    ("created_at", "TIMESTAMP"),
    ("updated_at", "TIMESTAMP"),
    ("source_updated_at", "TIMESTAMP"),
    ("ingested_at", "TIMESTAMP"),
    ("batch_id", "STRING"),
    ("source_doc", "STRING"),
]


class CashierRemittanceItemsPlugin:
    def __init__(self) -> None:
        self.spec = CollectionSpec(
            collection_name="cashier_remittance_items",
            merge_key="mongo_id",
            raw_schema=RAW_SCHEMA,
            curated_schema=[field for field in RAW_SCHEMA if field[0] != "batch_id"],
            mongo_date_field="date_remitted",
        )

    def normalize_doc(self, doc: Dict[str, Any], batch_id: str, ingested_at: datetime) -> Dict[str, Any]:
        created_at = parse_dt(doc.get("createdAt")) or parse_dt(doc.get("created_at"))
        updated_at = parse_dt(doc.get("updatedAt")) or parse_dt(doc.get("updated_at"))
        remittance_date = parse_dt(doc.get("remittance_date"))
        date_remitted = parse_dt(doc.get("date_remitted"))

        source_updated_at = max(
            [d for d in [updated_at, created_at, date_remitted, remittance_date] if d is not None],
            default=ingested_at,
        )

        return {
            "mongo_id": str(doc.get("_id")) if doc.get("_id") is not None else None,
            "remittance_id": str(doc.get("remittance_id")) if doc.get("remittance_id") is not None else None,
            "cashier_id": str(doc.get("cashier_id")) if doc.get("cashier_id") is not None else None,
            "email": doc.get("email"),
            "cashier_name": doc.get("cashier_name"),
            "sales_point": doc.get("sales_point"),
            "region": doc.get("region"),
            "payment_status": doc.get("payment_status"),
            "terminal_id": str(doc.get("terminal_id")) if doc.get("terminal_id") is not None else None,
            "phone_number": str(doc.get("phone_number")) if doc.get("phone_number") is not None else None,
            "transaction_limit": str(doc.get("transaction_limit")) if doc.get("transaction_limit") is not None else None,
            "transaction_count": int(doc.get("transaction_count")) if doc.get("transaction_count") is not None else None,
            "total_expected_amount": to_decimal(doc.get("total_expected_amount")),
            "total_remitted_amount": to_decimal(doc.get("total_remitted_amount")),
            "outstanding_balance": to_decimal(doc.get("outstanding_balance")),
            "excess_amount": to_decimal(doc.get("excess_amount")),
            "remittance_date": remittance_date.isoformat() if remittance_date else None,
            "date_remitted": date_remitted.isoformat() if date_remitted else None,
            "created_at": created_at.isoformat() if created_at else None,
            "updated_at": updated_at.isoformat() if updated_at else None,
            "source_updated_at": source_updated_at.isoformat(),
            "ingested_at": ingested_at.isoformat(),
            "batch_id": batch_id,
            "source_doc": json.dumps(doc, default=json_default, ensure_ascii=True),
        }
