from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from repositories.md_mongo_queries import get_md_mongo_pipeline
from repositories.md_mysql_queries import get_md_mysql_queries
from repositories.md_postgres_queries import get_md_postgres_queries


MongoExecutor = Callable[[str, list[dict[str, Any]]], list[dict[str, Any]]]
SqlExecutor = Callable[[str, str, tuple[Any, ...]], Any]


@dataclass
class MDMetrics:
    mongo_executor: MongoExecutor
    mysql_executor: SqlExecutor
    postgres_executor: SqlExecutor
    tz_name: str = "Africa/Lagos"

    def get_daily_metrics(self, start: datetime, end: datetime) -> dict[str, Any]:
        sales_by_provider = self._get_sales_by_provider(start, end)
        
        # Calculate total sales by summing up provider sales
        total_amount = sum(item.get("totalAmount", 0) for item in sales_by_provider)
        total_commission = sum(item.get("totalCommission", 0) for item in sales_by_provider)
        transaction_count = sum(item.get("count", 0) for item in sales_by_provider)
        total_sales = {
            "total_amount": total_amount,
            "total_commission": total_commission,
            "transaction_count": transaction_count,
        }

        sales_by_user_category = self._get_sales_by_user_category(start, end)
        sales_by_payment_method = self._get_sales_by_payment_method(start, end)
        sales_by_channel = self._get_sales_by_channel(start, end)
        wallet_funding = self._get_wallet_funding(start, end)
        wallet_reversals = self._get_wallet_reversals(start, end)
        total_collections = self._get_total_collections(start, end)
        collections_by_payment_method = self._get_collections_by_payment_method(start, end)
        return {
            "total_sales": total_sales,
            "sales_by_user_category": sales_by_user_category,
            "sales_by_payment_method": sales_by_payment_method,
            "sales_by_channel": sales_by_channel,
            "sales_by_provider": sales_by_provider,
            "wallet_funding": wallet_funding,
            "wallet_reversals": wallet_reversals,
            "total_collections": total_collections,
            "collections_by_payment_method": collections_by_payment_method,
        }

    def get_day_range(self, date: datetime) -> tuple[datetime, datetime]:
        local = date.astimezone(ZoneInfo(self.tz_name))
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        return start, end

    def _get_sales_by_user_category(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        pipeline = get_md_mongo_pipeline("sales_by_user_category", start, end)
        rows = self.mongo_executor("sales_by_user_category", pipeline) or []
        return rows

    def _get_sales_by_payment_method(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        pipeline = get_md_mongo_pipeline("sales_by_payment_method", start, end)
        rows = self.mongo_executor("sales_by_payment_method", pipeline) or []
        return rows

    def _get_sales_by_channel(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        pipeline = get_md_mongo_pipeline("sales_by_channel", start, end)
        rows = self.mongo_executor("sales_by_channel", pipeline) or []
        return rows

    def _get_sales_by_provider(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        pipeline = get_md_mongo_pipeline("sales_by_provider", start, end)
        rows = self.mongo_executor("sales_by_provider", pipeline) or []
        return rows

    def _get_wallet_funding(self, start: datetime, end: datetime) -> dict[str, Any]:
        queries = get_md_postgres_queries()
        result = self.postgres_executor("wallet_funding", queries["wallet_funding"], (start, end))
        count, total = self._normalize_aggregate(result)
        return {"count": count, "total": total}

    def _get_wallet_reversals(self, start: datetime, end: datetime) -> dict[str, Any]:
        queries = get_md_postgres_queries()
        result = self.postgres_executor("wallet_reversals", queries["wallet_reversals"], (start, end))
        count, total = self._normalize_aggregate(result)
        return {"count": count, "total": total}

    def _get_total_collections(self, start: datetime, end: datetime) -> dict[str, Any]:
        queries = get_md_mysql_queries()
        result = self.mysql_executor("total_collections", queries["total_collections"], (start, end))
        count, total = self._normalize_aggregate(result)
        return {"count": count, "total": total}

    def _get_collections_by_payment_method(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        queries = get_md_mysql_queries()
        rows = self.mysql_executor("collections_by_payment_method", queries["collections_by_payment_method"], (start, end))
        if not rows:
            return []
        if isinstance(rows, (list, tuple)):
            return [
                {
                    "payment_method": row[0],
                    "count": int(row[1] or 0),
                    "total": float(row[2] or 0.0),
                }
                for row in rows
            ]
        return []



    def _normalize_aggregate(self, result: Any) -> tuple[int, float]:
        if result is None:
            return 0, 0.0

        if isinstance(result, dict):
            count = result.get("count", result.get("COUNT", 0))
            total = result.get("total", result.get("TOTAL", 0.0))
            return int(count or 0), float(total or 0)

        if isinstance(result, (list, tuple)):
            if len(result) >= 2 and not isinstance(result[0], dict):
                return int(result[0] or 0), float(result[1] or 0)
            if result and isinstance(result[0], dict):
                first = result[0]
                return self._normalize_aggregate(first)

        return 0, 0.0

    def _normalize_single_value(self, result: Any) -> float:
        if result is None:
            return 0.0

        if isinstance(result, dict):
            total = result.get("total", result.get("TOTAL", 0.0))
            return float(total or 0)

        if isinstance(result, (list, tuple)):
            if result and not isinstance(result[0], dict):
                return float(result[0] or 0)
            if result and isinstance(result[0], dict):
                first = result[0]
                return self._normalize_single_value(first)

        return 0.0
