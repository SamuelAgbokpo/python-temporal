from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

from repositories.mongo_queries import get_mongo_pipeline
from repositories.mysql_queries import get_mysql_queries
from repositories.postgres_queries import get_postgres_queries
from services.slide_creator import TableDataData


MongoExecutor = Callable[[list[dict[str, Any]]], list[dict[str, Any]]]
SqlExecutor = Callable[[str, tuple[Any, ...]], Any]


@dataclass
class AccountMetrics:
    mongo_executor: MongoExecutor
    mysql_executor: SqlExecutor
    postgres_executor: SqlExecutor
    tz_name: str = "Africa/Lagos"

    def get_weekly_metrics(self, start: datetime, end: datetime) -> dict[str, Any]:
        service_table = self._build_service_table(start, end)
        collections_table = self._build_collections_table(start, end)
        daily_trend = self._build_daily_status_trend(start, end)
        daily_service_status_table = self._build_daily_service_status_summary(start, end)
        kpi_cards = self._build_kpi_cards(start, end, daily_trend)
        util_assets = self._build_util_performance_assets(start, end)
        util_insights = self._build_util_insights(
            util_assets["rows"],
            daily_trend["totals"]["total_transactions"],
            service_table,
        )
        return {
            "service_table": service_table,
            "collections_table": collections_table,
            "kpi_cards": kpi_cards,
            "daily_status_chart": daily_trend["chart"],
            "daily_service_status_table": daily_service_status_table,
            "util_table": util_assets["table"],
            "util_chart": util_assets["chart"],
            "util_insight_cards": util_insights,
        }

    def get_daily_metrics(self, start: datetime, end: datetime) -> dict[str, TableDataData]:
        merchants_table = self._build_active_merchants_table(start, end)
        return {"active_merchants_table": merchants_table}

    def get_week_ranges(self, reference: datetime | None = None) -> tuple[datetime, datetime]:
        now = reference or datetime.now(ZoneInfo(self.tz_name))
        start = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        end = start + timedelta(days=7)
        return start, end

    def get_day_range(self, date: datetime) -> tuple[datetime, datetime]:
        local = date.astimezone(ZoneInfo(self.tz_name))
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        return start, end

    def _build_service_table(self, start: datetime, end: datetime) -> TableDataData:
        pipeline = get_mongo_pipeline("service_transaction_summary", start, end)
        rows = self.mongo_executor(pipeline) or []

        table_rows: list[list[str]] = []
        for row in rows:
            table_rows.append(
                [
                    str(row.get("service", "")),
                    self._format_int(row.get("count")),
                    self._format_amount(row.get("totalAmount")),
                    self._format_amount(row.get("totalCommission")),
                ]
            )

        return TableDataData(
            headers=["Service", "Count", "Total Amount", "Total Commission paid out"],
            rows=table_rows,
        )

    def _build_active_merchants_table(self, start: datetime, end: datetime) -> TableDataData:
        pipeline = get_mongo_pipeline("active_merchants_weekly", start, end)
        rows = self.mongo_executor(pipeline) or []

        table_rows: list[list[str]] = []
        for row in rows:
            table_rows.append(
                [
                    str(row.get("merchant_id", "")),
                    str(row.get("merchant_code", "")),
                    str(row.get("business_name", "")),
                    self._format_int(row.get("count")),
                    self._format_amount(row.get("totalAmount")),
                    self._format_amount(row.get("totalCommission")),
                ]
            )

        return TableDataData(
            headers=[
                "Merchant ID",
                "Merchant Code",
                "Business Name",
                "Count",
                "Total Amount",
                "Total Commission",
            ],
            rows=table_rows,
        )

    def _build_kpi_cards(
        self,
        start: datetime,
        end: datetime,
        daily_trend: dict[str, Any],
    ) -> dict[str, str]:
        service_pipeline = get_mongo_pipeline("service_transaction_summary", start, end)
        service_rows = self.mongo_executor(service_pipeline) or []
        total_amount = sum(float(row.get("totalAmount", 0) or 0) for row in service_rows)

        merchants_pipeline = get_mongo_pipeline("active_merchants_weekly", start, end)
        merchant_rows = self.mongo_executor(merchants_pipeline) or []
        active_merchants = len(merchant_rows)

        total_tx = daily_trend["totals"]["total_transactions"]
        fulfilled_tx = daily_trend["totals"]["total_fulfilled"]
        success_rate = (fulfilled_tx / total_tx * 100) if total_tx > 0 else 0.0

        avg_revenue = (total_amount / active_merchants) if active_merchants > 0 else 0.0

        return {
            "Total Transaction Amount": self._format_amount(total_amount),
            "Active Merchants": self._format_int(active_merchants),
            "Transaction Success Rate": self._format_pct(success_rate),
            "Avg Revenue / Merchant": self._format_amount(avg_revenue),
        }

    def _build_daily_status_trend(self, start: datetime, end: datetime) -> dict[str, Any]:
        day_start = start
        categories: list[str] = []
        totals_series: list[int] = []
        fulfilled_series: list[int] = []
        failed_series: list[int] = []
        success_rate_series: list[float] = []

        total_transactions = 0
        total_fulfilled = 0

        while day_start < end:
            day_end = day_start + timedelta(days=1)
            pipeline = get_mongo_pipeline("daily_status_summary", day_start, day_end)
            rows = self.mongo_executor(pipeline) or []
            row = rows[0] if rows else {}

            daily_total = int(row.get("total_transactions", 0) or 0)
            daily_fulfilled = int(row.get("total_fulfilled", 0) or 0)
            daily_failed = int(row.get("total_failed", 0) or 0)
            daily_success = (daily_fulfilled / daily_total * 100) if daily_total > 0 else 0.0

            categories.append(day_start.strftime("%a"))
            totals_series.append(daily_total)
            fulfilled_series.append(daily_fulfilled)
            failed_series.append(daily_failed)
            success_rate_series.append(round(daily_success, 2))

            total_transactions += daily_total
            total_fulfilled += daily_fulfilled

            day_start = day_end

        chart = {
            "categories": categories,
            "series": [
                {"name": "Total", "values": totals_series},
                {"name": "Fulfilled", "values": fulfilled_series},
                {"name": "Failed", "values": failed_series},
            ],
        }
        success_chart = {
            "categories": categories,
            "series": [
                {"name": "Success Rate %", "values": success_rate_series},
            ],
        }

        return {
            "chart": chart,
            "success_chart": success_chart,
            "totals": {
                "total_transactions": total_transactions,
                "total_fulfilled": total_fulfilled,
            },
        }

    def _build_daily_service_status_summary(self, start: datetime, end: datetime) -> dict[str, TableDataData]:
        day_start = start
        service_data: dict[str, dict[str, dict[str, int]]] = {}
        days_in_order: list[str] = []

        while day_start < end:
            day_end = day_start + timedelta(days=1)
            day_str = day_start.strftime("%a")
            days_in_order.append(day_str)

            pipeline = get_mongo_pipeline("daily_service_status_summary", day_start, day_end)
            rows = self.mongo_executor(pipeline) or []

            for row in rows:
                service = str(row.get("service", ""))
                if not service:
                    continue
                if service not in service_data:
                    service_data[service] = {}

                service_data[service][day_str] = {
                    "total_transactions": int(row.get("total_transactions") or 0),
                    "total_fulfilled": int(row.get("total_fulfilled") or 0),
                    "total_failed": int(row.get("total_failed") or 0),
                    "total_inprogress": int(row.get("total_inprogress") or 0),
                }

            day_start = day_end

        result_tables: dict[str, TableDataData] = {}
        for service, day_map in service_data.items():
            table_rows: list[list[str]] = []
            for day_str in days_in_order:
                day_metrics = day_map.get(day_str, {
                    "total_transactions": 0,
                    "total_fulfilled": 0,
                    "total_failed": 0,
                    "total_inprogress": 0,
                })
                table_rows.append(
                    [
                        day_str,
                        self._format_int(day_metrics["total_transactions"]),
                        self._format_int(day_metrics["total_fulfilled"]),
                        self._format_int(day_metrics["total_failed"]),
                        self._format_int(day_metrics["total_inprogress"]),
                    ]
                )

            result_tables[service] = TableDataData(
                headers=[
                    "Day",
                    "Total Transactions",
                    "Fulfilled",
                    "Failed",
                    "In Progress",
                ],
                rows=table_rows,
            )

        return result_tables

    def _build_util_performance_assets(self, start: datetime, end: datetime) -> dict[str, Any]:
        pipeline = get_mongo_pipeline("util_performance_summary", start, end)
        rows = self.mongo_executor(pipeline) or []

        table_rows: list[list[str]] = []
        for row in rows:
            table_rows.append(
                [
                    str(row.get("util", "")),
                    self._format_int(row.get("count")),
                    self._format_amount(row.get("totalAmount")),
                    self._format_amount(row.get("totalCommission")),
                ]
            )

        chart_rows = rows[:5]
        chart = {
            "categories": [str(r.get("util", "")) for r in chart_rows],
            "series": [
                {
                    "name": "Total Amount",
                    "values": [float(r.get("totalAmount", 0) or 0) for r in chart_rows],
                }
            ],
        }

        return {
            "table": TableDataData(
                headers=["Util", "Count", "Total Amount", "Total Commission paid out"],
                rows=table_rows,
            ),
            "chart": chart,
            "rows": rows,
        }

    def _build_util_insights(
        self,
        rows: list[dict[str, Any]],
        total_transactions: int,
        service_table: TableDataData,
    ) -> dict[str, str]:
        top_util = rows[0] if rows else {}
        bottom_util = rows[-1] if rows else {}

        total_amount = 0.0
        for row in service_table.rows:
            if len(row) >= 3:
                try:
                    total_amount += float(str(row[2]).replace(",", ""))
                except ValueError:
                    continue

        revenue_per_tx = (
            total_amount / total_transactions if total_transactions > 0 else 0.0
        )

        top_amount = self._format_amount(top_util.get("totalAmount", 0))
        bottom_amount = self._format_amount(bottom_util.get("totalAmount", 0))
        top_label = f"{top_util.get('util', 'N/A')} - {top_amount}"
        bottom_label = f"{bottom_util.get('util', 'N/A')} - {bottom_amount}"

        return {
            "Top Performing Product": top_label,
            "Underperforming Segment": bottom_label,
            "Revenue / Transaction": self._format_amount(revenue_per_tx),
        }

    def _build_collections_table(self, start: datetime, end: datetime) -> TableDataData:
        mysql_queries = get_mysql_queries()
        postgres_queries = get_postgres_queries()

        collections = self.mysql_executor(mysql_queries["collections_summary"], (start, end))
        pending = self.mysql_executor(mysql_queries["pending_payment_attempts"], (start, end))
        transfers = self.postgres_executor(postgres_queries["bank_transfer_debits"], (start, end))

        collections_row = self._aggregate_row("Collections (Successful)", collections)
        pending_row = self._aggregate_row("Collections (Pending)", pending)
        transfers_row = self._aggregate_row("Transfers (Bank)", transfers)

        return TableDataData(
            headers=["Metric", "Count", "Total Amount"],
            rows=[collections_row, pending_row, transfers_row],
        )

    def _aggregate_row(self, label: str, result: Any) -> list[str]:
        count, total = self._normalize_aggregate(result)
        return [label, self._format_int(count), self._format_amount(total)]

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

    def _format_int(self, value: Any) -> str:
        try:
            return f"{int(value):,}"
        except (TypeError, ValueError):
            return "0"

    def _format_amount(self, value: Any) -> str:
        try:
            return f"{float(value):,.2f}"
        except (TypeError, ValueError):
            return "0.00"

    def _format_pct(self, value: Any) -> str:
        try:
            return f"{float(value):.2f}%"
        except (TypeError, ValueError):
            return "0.00%"
