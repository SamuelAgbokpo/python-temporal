from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Tuple


def _to_int(value: Any) -> int:
    try:
        return int(str(value).replace(",", "").replace("₦", "").strip())
    except (TypeError, ValueError):
        return 0


def _to_float(value: Any) -> float:
    try:
        return float(str(value).replace(",", "").replace("₦", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _total_transaction_count(service_table: Dict[str, Any]) -> int:
    rows = service_table.get("rows", []) if isinstance(service_table, dict) else []
    total = 0
    for row in rows:
        if len(row) >= 2:
            total += _to_int(row[1])
    return total


def _daily_fulfilled_failed_totals(daily_status_chart: Dict[str, Any]) -> tuple[int, int]:
    series = daily_status_chart.get("series", []) if isinstance(daily_status_chart, dict) else []
    fulfilled_series = next((s for s in series if s.get("name") == "Fulfilled"), None)
    failed_series = next((s for s in series if s.get("name") == "Failed"), None)
    fulfilled_total = int(sum(fulfilled_series.get("values", []))) if fulfilled_series else 0
    failed_total = int(sum(failed_series.get("values", []))) if failed_series else 0
    return fulfilled_total, failed_total


def build_account_report_payload(
    report_name: str,
    date_range: Dict[str, Tuple[str, str]],
    tables: Dict[str, Any],
    outputs: Dict[str, Any],
    generated_at: datetime | None = None,
    timezone: str | None = None,
) -> Dict[str, Any]:
    generated_at = generated_at or datetime.utcnow()
    period = date_range.get("week", ("", ""))
    period_start, period_end = period[0], period[1]

    kpi_cards = tables.get("kpi_cards", {}) if isinstance(tables.get("kpi_cards", {}), dict) else {}
    service_table = tables.get("service_table", {}) if isinstance(tables.get("service_table", {}), dict) else {}
    daily_status_chart = tables.get("daily_status_chart", {}) if isinstance(tables.get("daily_status_chart", {}), dict) else {}

    total_amount = kpi_cards.get("Total Transaction Amount", "0")
    active_merchants = kpi_cards.get("Active Merchants", "0")
    success_rate = kpi_cards.get("Transaction Success Rate", "0")
    avg_revenue = kpi_cards.get("Avg Revenue / Merchant", "0")

    non_active_merchants = tables.get("non_active_merchants_count", 0)
    total_tx_count = _total_transaction_count(service_table)
    fulfilled_total, failed_total = _daily_fulfilled_failed_totals(daily_status_chart)

    payload = {
        "report_type": "account",
        "report_name": report_name,
        "generated_at": generated_at.isoformat(),
        "period_start": period_start,
        "period_end": period_end,
        "timezone": timezone,
        "version": "v1",
        "summary": {
            "total_transaction_amount": _to_float(total_amount),
            "active_merchants": _to_int(active_merchants),
            "transaction_success_rate": _to_float(success_rate),
            "avg_revenue_per_merchant": _to_float(avg_revenue),
            "non_active_merchants": _to_int(non_active_merchants),
            "total_transaction_count": _to_int(total_tx_count),
        },
        "raw": {
            "service_table": tables.get("service_table"),
            "collections_table": tables.get("collections_table"),
            "daily_status_chart": tables.get("daily_status_chart"),
            "daily_service_status_table": tables.get("daily_service_status_table"),
            "util_table": tables.get("util_table"),
            "util_chart": tables.get("util_chart"),
            "util_insight_cards": tables.get("util_insight_cards"),
        },
        "derived": {
            "daily_fulfilled_failed_totals": {
                "fulfilled": fulfilled_total,
                "failed": failed_total,
            },
        },
        "outputs": {
            "presentation_path": outputs.get("presentation_path"),
            "local_presentation_path": outputs.get("local_presentation_path"),
            "merchant_activity_report_path": tables.get("merchant_activity_report_path"),
        },
    }
    return payload
