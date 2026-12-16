import asyncio
import logging
import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path
from typing import Any, Dict, List, Tuple

import psycopg2
import pandas as pd
from pymongo.collection import Collection
from temporalio import activity
from pptx.util import Inches, Pt
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.dml.color import RGBColor

from clients.mongo_client import MongoClientManager
from clients.mysql_client import MySqlClientManager
from clients.postgres_client import PostgresClientManager
from repositories.mongo_queries import get_mongo_pipeline
from repositories.mysql_queries import get_mysql_queries
from repositories.postgres_queries import get_postgres_queries
from services.account_metrics import AccountMetrics
from services.report_payloads import build_account_report_payload
from services.notification_service import NotificationService
from services.storage_service import StorageService
from repositories.report_history_repo import save_report, fetch_report_history
from services.slide_creator import (
    SlideCreator,
    HeaderData,
    TableDataData,
    ChartDataData,
    CoverKpiCardData,
)

logger = logging.getLogger(__name__)

_mongo_manager: MongoClientManager | None = None
_postgres_manager: PostgresClientManager | None = None
_payment_mysql_manager: MySqlClientManager | None = None
_user_mgt_mysql_manager: MySqlClientManager | None = None


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _get_mongo_collection() -> Collection:
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env()
    db = _mongo_manager.get_database()
    collection_name = _env(
        "WEEKLY_REPORT_MONGODB_COLLECTION", "bill_payment_transaction_items"
    )
    logger.info(
        "Using Mongo collection",
        extra={
            "database": _mongo_manager.database,
            "collection": collection_name,
        },
    )
    return db[collection_name]


def _get_postgres_connection():
    global _postgres_manager
    if _postgres_manager is None:
        _postgres_manager = PostgresClientManager.from_env()
    return _postgres_manager.connect()


def _get_payment_mysql_manager() -> MySqlClientManager:
    global _payment_mysql_manager
    if _payment_mysql_manager is None:
        if _env("WEEKLY_REPORT_PAYMENT_MYSQL_HOST"):
            _payment_mysql_manager = MySqlClientManager.from_env(
                host_env="WEEKLY_REPORT_PAYMENT_MYSQL_HOST",
                port_env="WEEKLY_REPORT_PAYMENT_MYSQL_PORT",
                database_env="WEEKLY_REPORT_PAYMENT_MYSQL_DATABASE",
                username_env="WEEKLY_REPORT_PAYMENT_MYSQL_USERNAME",
                password_env="WEEKLY_REPORT_PAYMENT_MYSQL_PASSWORD",
                connect_timeout_env="WEEKLY_REPORT_PAYMENT_MYSQL_CONNECT_TIMEOUT",
            )
        else:
            _payment_mysql_manager = MySqlClientManager.from_env()
    return _payment_mysql_manager


def _get_user_mgt_mysql_manager() -> MySqlClientManager:
    global _user_mgt_mysql_manager
    if _user_mgt_mysql_manager is None:
        _user_mgt_mysql_manager = MySqlClientManager.from_env(
            host_env="WEEKLY_REPORT_USER_MGT_MYSQL_HOST",
            port_env="WEEKLY_REPORT_USER_MGT_MYSQL_PORT",
            database_env="WEEKLY_REPORT_USER_MGT_MYSQL_DATABASE",
            username_env="WEEKLY_REPORT_USER_MGT_MYSQL_USERNAME",
            password_env="WEEKLY_REPORT_USER_MGT_MYSQL_PASSWORD",
            connect_timeout_env="WEEKLY_REPORT_USER_MGT_MYSQL_CONNECT_TIMEOUT",
        )
    return _user_mgt_mysql_manager


async def _run_mysql_query(
    manager: MySqlClientManager,
    query: str,
    params: tuple[Any, ...],
) -> tuple[int, float]:
    conn = await manager.connect()
    try:
        async with conn.cursor() as cursor:
            await cursor.execute(query, params)
            row = await cursor.fetchone()
            if not row:
                return 0, 0.0
            return int(row[0] or 0), float(row[1] or 0)
    finally:
        conn.close()


async def _run_mysql_query_all(
    manager: MySqlClientManager,
    query: str,
    params: tuple[Any, ...] | None = None,
) -> list[tuple[Any, ...]]:
    conn = await manager.connect()
    try:
        async with conn.cursor() as cursor:
            await cursor.execute(query, params or ())
            rows = await cursor.fetchall()
            return list(rows)
    finally:
        conn.close()


def _execute_payment_mysql_aggregate(query: str, start: datetime, end: datetime) -> tuple[int, float]:
    return asyncio.run(_run_mysql_query(_get_payment_mysql_manager(), query, (start, end)))


def _execute_user_mgt_mysql_query_all(
    query: str,
    params: tuple[Any, ...] | None = None,
) -> list[tuple[Any, ...]]:
    return asyncio.run(_run_mysql_query_all(_get_user_mgt_mysql_manager(), query, params))


def _execute_postgres_aggregate(query: str, start: datetime, end: datetime) -> tuple[int, float]:
    conn = _get_postgres_connection()
    with conn.cursor() as cursor:
        cursor.execute(query, (start, end))
        row = cursor.fetchone()
    if not row:
        return 0, 0.0
    return int(row[0] or 0), float(row[1] or 0)


def _execute_mongo_pipeline(pipeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    collection = _get_mongo_collection()
    match_stage = pipeline[0].get("$match", {}) if pipeline else {}
    logger.info("Running Mongo pipeline", extra={"match": match_stage})
    results = list(collection.aggregate(pipeline, allowDiskUse=True))
    logger.info("Mongo pipeline completed", extra={"rows": len(results)})
    return results


def _table_to_dict(table) -> Dict[str, Any]:
    return {
        "headers": list(table.headers),
        "rows": [list(row) for row in table.rows],
    }


def _table_from_dict(data: Dict[str, Any]) -> TableDataData:
    return TableDataData(
        headers=[str(h) for h in data.get("headers", [])],
        rows=[[str(v) for v in row] for row in data.get("rows", [])],
    )


def _get_account_report_recipients() -> list[str]:
    raw = _env("ACCOUNT_REPORT_TO_EMAILS") or _env("WEEKLY_REPORT_ZOHO_TO_EMAILS")
    return [email.strip() for email in raw.split(",") if email.strip()]


def _get_account_report_cc_recipients() -> list[str]:
    raw = (
        _env("ACCOUNT_REPORT_CC_EMAILS")
        or _env("WEEKLY_REPORT_ZOHO_CC_EMAILS")
        or _env("NOTIFY_CC_EMAILS")
    )
    return [email.strip() for email in raw.split(",") if email.strip()]


def _attachment_from_file_path(file_path: str) -> Tuple[str, bytes, str] | None:
    try:
        with open(file_path, "rb") as f:
            content_bytes = f.read()
        filename = file_path.split("\\")[-1].split("/")[-1]
        content_type = (
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        )
        if filename.lower().endswith(".xlsx"):
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return filename, content_bytes, content_type
    except Exception as exc:
        logger.error("Failed to load attachment from path '%s': %s", file_path, exc)
        return None


def _split_table_rows(
    table: TableDataData,
    rows_per_slide: int = 10,
) -> list[TableDataData]:
    chunks: list[TableDataData] = []
    rows = list(table.rows)
    for idx in range(0, len(rows), rows_per_slide):
        chunks.append(
            TableDataData(
                headers=list(table.headers),
                rows=[list(row) for row in rows[idx : idx + rows_per_slide]],
            )
        )
    return chunks


def _format_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def _format_period(start_raw: str, end_raw: str) -> str:
    try:
        start_dt = datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S")
        end_dt = datetime.strptime(end_raw, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return f"{start_raw} to {end_raw}".strip()
    if start_dt.year == end_dt.year:
        return f"Week of {start_dt.strftime('%b %d')}–{end_dt.strftime('%b %d, %Y')}"
    return f"Week of {start_dt.strftime('%b %d, %Y')}–{end_dt.strftime('%b %d, %Y')}"


def _fmt_compact(value: Any, digits: int = 1) -> str:
    try:
        num = float(str(value).replace(",", "").replace("₦", "").strip())
    except (TypeError, ValueError):
        return str(value)
    abs_num = abs(num)
    if abs_num >= 1_000_000_000:
        return f"{num / 1_000_000_000:.{digits}f}B"
    if abs_num >= 1_000_000:
        return f"{num / 1_000_000:.{digits}f}M"
    if abs_num >= 1_000:
        return f"{num / 1_000:.{digits}f}K"
    return f"{num:.0f}"


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value)
    formats = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _to_number(value: Any) -> float:
    try:
        return float(str(value).replace(",", "").replace("₦", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _pct_change(current: float, previous: float) -> float | None:
    if previous == 0:
        return None
    return ((current - previous) / previous) * 100.0


def _with_wow(display: str, current: float, previous: float | None) -> str:
    if previous is None:
        return display
    change = _pct_change(current, previous)
    if change is None:
        return display
    sign_pct = "+" if change >= 0 else "-"
    display_text = str(display)
    if "%" in display_text:
        prev_text = f"{previous:.1f}%"
    elif "." in display_text:
        prev_text = f"{previous:,.2f}"
    else:
        prev_text = f"{int(round(previous)):,}"
    return f"{display} WoW:{prev_text}|Trend:{sign_pct}{abs(change):.1f}%"


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


@activity.defn
def get_account_week_range() -> Dict[str, Tuple[str, str]]:
    tz_name = _env("WEEKLY_REPORT_TIMEZONE", "Africa/Lagos")
    try:
        tz = ZoneInfo(tz_name)
        now = datetime.now(tz)
    except ZoneInfoNotFoundError:
        logger.warning(
            "Time zone not found; falling back to local time",
            extra={"tz": tz_name},
        )
        tz = None
        now = datetime.now().astimezone()
    today = now.date()
    days_since_friday = (today.weekday() - 4) % 7
    target_friday = today - timedelta(days=days_since_friday)

    if tz is None:
        start_dt = datetime.combine(target_friday - timedelta(days=7), time.min).astimezone()
        end_dt = datetime.combine(target_friday, time.min).astimezone()
    else:
        start_dt = datetime.combine(target_friday - timedelta(days=7), time.min, tzinfo=tz)
        end_dt = datetime.combine(target_friday, time.min, tzinfo=tz)

    logger.info(
        "Computed account week range",
        extra={
            "start": start_dt.isoformat(),
            "end": end_dt.isoformat(),
            "tz": str(tz or now.tzinfo),
        },
    )
    return {
        "week": (
            start_dt.strftime("%Y-%m-%d %H:%M:%S"),
            end_dt.strftime("%Y-%m-%d %H:%M:%S"),
        )
    }


@activity.defn
def build_account_weekly_tables(
    date_range: Dict[str, Tuple[str, str]]
) -> Dict[str, Any]:
    start_raw, end_raw = date_range["week"]
    logger.info(
        "Building weekly tables",
        extra={"start": start_raw, "end": end_raw},
    )
    start = datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S")
    end = datetime.strptime(end_raw, "%Y-%m-%d %H:%M:%S")

    metrics = AccountMetrics(
        mongo_executor=_execute_mongo_pipeline,
        mysql_executor=lambda q, p: _execute_payment_mysql_aggregate(q, p[0], p[1]),
        postgres_executor=lambda q, p: _execute_postgres_aggregate(q, p[0], p[1]),
    )

    results = metrics.get_weekly_metrics(start, end)

    mysql_queries = get_mysql_queries()
    approved_query = mysql_queries.get("list_of_all_approved_merchants", "")
    approved_rows: list[tuple[Any, ...]] = []
    if approved_query:
        approved_rows = _execute_user_mgt_mysql_query_all(approved_query)

    approved_columns = [
        "merchant_id",
        "business_type",
        "merchant_code",
        "business_name",
        "official_email",
        "phone_number",
    ]
    approved_merchants = [
        {approved_columns[idx]: row[idx] for idx in range(len(approved_columns))}
        for row in approved_rows
        if len(row) >= len(approved_columns)
    ]

    active_pipeline = get_mongo_pipeline("active_merchants_weekly", start, end)
    active_rows = _execute_mongo_pipeline(active_pipeline) or []
    active_ids = {str(row.get("merchant_id", "")) for row in active_rows}

    active_merchants = [
        row for row in approved_merchants if str(row.get("merchant_id", "")) in active_ids
    ]
    non_active_merchants = [
        row for row in approved_merchants if str(row.get("merchant_id", "")) not in active_ids
    ]

    non_active_count = len(non_active_merchants)

    report_dir = Path(
        os.getenv("WEEKLY_REPORT_PPT_OUTPUT_DIR")
        or os.getenv("NEWSLETTER_PPT_OUTPUT_DIR", "generated_reports")
    ).expanduser().resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    report_filename = f"merchant_activity_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}.xlsx"
    report_path = _unique_path(report_dir / report_filename)

    with pd.ExcelWriter(report_path, engine="openpyxl") as writer:
        pd.DataFrame(active_merchants).to_excel(
            writer, sheet_name="active_merchants", index=False
        )
        pd.DataFrame(non_active_merchants).to_excel(
            writer, sheet_name="non_active_merchants", index=False
        )

    logger.info("Weekly tables built", extra={"tables": list(results.keys())})
    return {
        "service_table": _table_to_dict(results["service_table"]),
        "collections_table": _table_to_dict(results["collections_table"]),
        "kpi_cards": results["kpi_cards"],
        "daily_status_chart": results["daily_status_chart"],
        "daily_service_status_table": {
            service: _table_to_dict(table)
            for service, table in results["daily_service_status_table"].items()
        },
        "util_table": _table_to_dict(results["util_table"]),
        "util_chart": results["util_chart"],
        "util_insight_cards": results["util_insight_cards"],
        "date_range": date_range,
        "non_active_merchants_count": non_active_count,
        "merchant_activity_report_path": str(report_path),
    }


@activity.defn
def build_account_daily_merchants_table(
    start: str, end: str
) -> Dict[str, Any]:
    logger.info("Building daily merchants table", extra={"start": start, "end": end})
    start_dt = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
    end_dt = datetime.strptime(end, "%Y-%m-%d %H:%M:%S")

    metrics = AccountMetrics(
        mongo_executor=_execute_mongo_pipeline,
        mysql_executor=lambda q, p: _execute_payment_mysql_aggregate(q, p[0], p[1]),
        postgres_executor=lambda q, p: _execute_postgres_aggregate(q, p[0], p[1]),
    )

    results = metrics.get_daily_metrics(start_dt, end_dt)
    logger.info("Daily merchants table built")
    return {
        "active_merchants_table": _table_to_dict(results["active_merchants_table"]),
        "date_range": {"day": (start, end)},
    }


@activity.defn
def generate_account_report_presentation(
    report_name: str,
    timestamp: str,
    date_range: Dict[str, Tuple[str, str]],
    tables: Dict[str, Any],
) -> Dict[str, Any]:
    logger.info(
        "Generating account report presentation",
        extra={
            "report_name": report_name,
            "timestamp": timestamp,
            "date_range": date_range,
        },
    )
    ppt_output_dir = os.getenv("WEEKLY_REPORT_PPT_OUTPUT_DIR") or os.getenv(
        "NEWSLETTER_PPT_OUTPUT_DIR", "generated_reports"
    )
    output_dir = Path(ppt_output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    template_name = _env("ACCOUNT_REPORT_TEMPLATE_NAME", "AccountPresentation1.pptx")
    prs = SlideCreator.create_presentation_with_template_cover(template_name=template_name)
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    creator = SlideCreator(prs)

    chart_count = 0
    kpi_cards = tables.get("kpi_cards", {})
    metric_count = len(kpi_cards) if isinstance(kpi_cards, dict) else 0
    slide_count = 8

    week = date_range.get("week", ("", ""))
    report_period = _format_period(week[0], week[1])
    history = fetch_report_history("account", limit=60)
    previous_summary = history[0].get("summary") if history else None
    daily_chart = tables.get("daily_status_chart", {}) or {}
    series = daily_chart.get("series", []) if isinstance(daily_chart, dict) else []
    total_series = next((s for s in series if s.get("name") == "Total"), None)
    total_tx = sum(total_series.get("values", [])) if total_series else 0

    kpi_cards = tables.get("kpi_cards", {}) if isinstance(tables.get("kpi_cards", {}), dict) else {}
    total_amount = kpi_cards.get("Total Transaction Amount", "0.00")
    success_rate = kpi_cards.get("Transaction Success Rate", "0.00%")

    creator.customize_template_cover(
        reporting_period=report_period,
        kpi_cards=[
            CoverKpiCardData(label="Total Transactions", value=_fmt_compact(total_tx)),
            CoverKpiCardData(label="Total Amount", value=_fmt_compact(total_amount)),
            CoverKpiCardData(label="Success Rate", value=str(success_rate), change_only=True),
        ],
        header_label="Weekly Report",
        brand_title="Accelerate Account Report",
        report_title="Weekly Account Performance Report",
        report_description="Summary of key account metrics for the reporting window",
    )
    non_active_count = tables.get("non_active_merchants_count", 0)
    if isinstance(kpi_cards, dict):
        kpi_cards = dict(kpi_cards)
        if "Active Merchants" in kpi_cards:
            kpi_cards["Active Users"] = kpi_cards.pop("Active Merchants")

        # Compute total transaction count from service summary
        service_table_raw = tables.get("service_table", {})
        service_table = _table_from_dict(service_table_raw)
        total_tx_count = 0
        for row in service_table.rows:
            if len(row) >= 2:
                try:
                    total_tx_count += int(str(row[1]).replace(",", ""))
                except ValueError:
                    continue

        kpi_cards["Non-Active Merchants"] = _format_int(non_active_count)
        kpi_cards["Total Transaction Count"] = _format_int(total_tx_count)

        # Apply WoW change based on previous saved report
        if isinstance(previous_summary, dict):
            prev_total_amount = _to_number(previous_summary.get("total_transaction_amount"))
            prev_active_users = _to_number(previous_summary.get("active_merchants"))
            prev_success_rate = _to_number(previous_summary.get("transaction_success_rate"))
            prev_avg_rev = _to_number(previous_summary.get("avg_revenue_per_merchant"))
            prev_non_active = _to_number(previous_summary.get("non_active_merchants"))
            prev_total_tx = _to_number(previous_summary.get("total_transaction_count"))

            kpi_cards["Total Transaction Amount"] = _with_wow(
                str(kpi_cards.get("Total Transaction Amount", "0.00")),
                _to_number(kpi_cards.get("Total Transaction Amount")),
                prev_total_amount,
            )
            kpi_cards["Active Users"] = _with_wow(
                str(kpi_cards.get("Active Users", "0")),
                _to_number(kpi_cards.get("Active Users")),
                prev_active_users,
            )
            kpi_cards["Transaction Success Rate"] = _with_wow(
                str(kpi_cards.get("Transaction Success Rate", "0.00%")),
                _to_number(kpi_cards.get("Transaction Success Rate")),
                prev_success_rate,
            )
            kpi_cards["Avg Revenue / Merchant"] = _with_wow(
                str(kpi_cards.get("Avg Revenue / Merchant", "0.00")),
                _to_number(kpi_cards.get("Avg Revenue / Merchant")),
                prev_avg_rev,
            )
            kpi_cards["Non-Active Merchants"] = _with_wow(
                str(kpi_cards.get("Non-Active Merchants", "0")),
                _to_number(kpi_cards.get("Non-Active Merchants")),
                prev_non_active,
            )
            kpi_cards["Total Transaction Count"] = _with_wow(
                str(kpi_cards.get("Total Transaction Count", "0")),
                _to_number(kpi_cards.get("Total Transaction Count")),
                prev_total_tx,
            )
        metric_count = len(kpi_cards)

    kpi_header = HeaderData(
        title="Weekly KPIs",
        subtitle="Highlights for the reporting window",
        show_date=True,
    )
    kpi_slide = creator.create_slide(kpi_header, footer_right_label="Weekly Account Report")
    if isinstance(kpi_cards, dict) and kpi_cards:
        creator.add_metrics(kpi_slide, kpi_cards, top=2.4, cards_per_row=3)

    service_header = HeaderData(
        title="Service Summary",
        subtitle="Transaction totals by service",
        show_date=False,
    )
    service_slide = creator.create_slide(service_header, footer_right_label="Weekly Account Report")
    service_table_raw = tables.get("service_table", {})
    service_table = _table_from_dict(service_table_raw)
    creator.add_table_chart(service_slide, service_table)

    status_chart_raw = tables.get("daily_status_chart", {})
    if isinstance(status_chart_raw, dict) and status_chart_raw:
        categories = status_chart_raw.get("categories", [])
        series = status_chart_raw.get("series", [])

        total_series = next((s for s in series if s.get("name") == "Total"), None)
        total_values = total_series.get("values", []) if total_series else []

        # Sort by total transactions descending for a ranked bar chart
        ranked = sorted(
            zip(categories, total_values),
            key=lambda item: item[1],
            reverse=True,
        )
        ranked_categories = [item[0] for item in ranked]
        ranked_totals = [item[1] for item in ranked]

        status_header = HeaderData(
            title="Daily Transactions Trend",
            subtitle="Total transactions per day (highest to lowest)",
            show_date=False,
        )
        status_slide = creator.create_slide(status_header, footer_right_label="Weekly Account Report")
        status_chart = ChartDataData(
            categories=ranked_categories,
            series=[{"name": "Total Transactions", "values": ranked_totals}],
        )
        creator.add_bar_chart(status_slide, status_chart)

        fulfilled_series = next((s for s in series if s.get("name") == "Fulfilled"), None)
        failed_series = next((s for s in series if s.get("name") == "Failed"), None)
        fulfilled_total = sum(fulfilled_series.get("values", [])) if fulfilled_series else 0
        failed_total = sum(failed_series.get("values", [])) if failed_series else 0

        proportion_header = HeaderData(
            title="Fulfilled vs Failed",
            subtitle="Share of total transactions",
            show_date=False,
        )
        proportion_slide = creator.create_slide(proportion_header, footer_right_label="Weekly Account Report")
        proportion_chart = ChartDataData(
            categories=["Fulfilled", "Failed"],
            series=[{"name": "Transactions", "values": [fulfilled_total, failed_total]}],
        )
        creator.add_pie_chart(proportion_slide, proportion_chart)

        # Add per-day detail in a rounded card next to the pie chart
        card = proportion_slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(9.2), Inches(2.05), Inches(3.6), Inches(3.4)
        )
        card.fill.solid()
        card.fill.fore_color.rgb = RGBColor(255, 255, 255)
        card.line.color.rgb = RGBColor(220, 220, 220)
        card.line.width = Pt(1.0)
        shadow = card.shadow
        shadow.inherit = False

        detail_box = proportion_slide.shapes.add_textbox(
            Inches(9.35), Inches(2.15), Inches(3.05), Inches(3.05)
        )
        dtf = detail_box.text_frame
        dtf.clear()
        dp = dtf.paragraphs[0]
        dp.text = "Daily Detail"
        dp.font.size = Pt(13)
        dp.font.bold = True
        dp.font.color.rgb = RGBColor(0, 0, 0)
        dp.line_spacing = 1.15
        dp.space_after = Pt(2)

        categories = status_chart_raw.get("categories", [])
        fulfilled_values = fulfilled_series.get("values", []) if fulfilled_series else []
        failed_values = failed_series.get("values", []) if failed_series else []
        for day, f_ok, f_fail in zip(categories, fulfilled_values, failed_values):
            day_total = int(f_ok) + int(f_fail)
            p = dtf.add_paragraph()
            p.text = f"{day}: {day_total} total, {int(f_ok)} fulfilled, {int(f_fail)} failed"
            p.font.size = Pt(11)
            p.font.color.rgb = RGBColor(92, 92, 92)
            p.line_spacing = 1.15
            p.space_after = Pt(2)

        # Add totals summary
        if fulfilled_values or failed_values:
            total_fulfilled = int(sum(fulfilled_values)) if fulfilled_values else 0
            total_failed = int(sum(failed_values)) if failed_values else 0
            total_all = total_fulfilled + total_failed
            p_total = dtf.add_paragraph()
            p_total.text = f"Total: {total_all} | Fulfilled: {total_fulfilled} | Failed: {total_failed}"
            p_total.font.size = Pt(11)
            p_total.font.bold = True
            p_total.font.color.rgb = RGBColor(0, 0, 0)
            p_total.line_spacing = 1.15
            p_total.space_after = Pt(2)

    daily_service_status_raw = tables.get("daily_service_status_table", {})
    if isinstance(daily_service_status_raw, dict) and daily_service_status_raw:
        services_list = list(daily_service_status_raw.keys())
        for i in range(0, len(services_list), 2):
            service_left = services_list[i]
            service_right = services_list[i+1] if i + 1 < len(services_list) else None

            if service_right:
                subtitle_text = f"Daily breakdown for {service_left} and {service_right}"
            else:
                subtitle_text = f"Daily breakdown for {service_left}"

            daily_service_header = HeaderData(
                title="Daily Service Status Breakdown",
                subtitle=subtitle_text,
                show_date=False,
            )
            daily_service_slide = creator.create_slide(
                daily_service_header,
                footer_right_label="Weekly Account Report",
            )

            # Left Table Label
            left_box = daily_service_slide.shapes.add_textbox(Inches(0.6), Inches(2.0), Inches(5.8), Inches(0.35))
            ltf = left_box.text_frame
            ltf.text = service_left
            lp = ltf.paragraphs[0]
            lp.font.size = Pt(14)
            lp.font.bold = True
            lp.font.color.rgb = RGBColor(0, 0, 0)

            # Left Table
            table_left_data = _table_from_dict(daily_service_status_raw[service_left])
            creator.add_table_chart(
                daily_service_slide,
                table_left_data,
                left=0.6,
                top=2.45,
                width=5.8,
                height=4.2
            )

            # Right Table if it exists
            if service_right:
                right_box = daily_service_slide.shapes.add_textbox(Inches(6.9), Inches(2.0), Inches(5.8), Inches(0.35))
                rtf = right_box.text_frame
                rtf.text = service_right
                rp = rtf.paragraphs[0]
                rp.font.size = Pt(14)
                rp.font.bold = True
                rp.font.color.rgb = RGBColor(0, 0, 0)

                table_right_data = _table_from_dict(daily_service_status_raw[service_right])
                creator.add_table_chart(
                    daily_service_slide,
                    table_right_data,
                    left=6.9,
                    top=2.45,
                    width=5.8,
                    height=4.2
                )

    util_insights = tables.get("util_insight_cards", {})
    if isinstance(util_insights, dict) and util_insights:
        util_insights_header = HeaderData(
            title="Utility Insights",
            subtitle="Top and bottom performers with revenue per transaction",
            show_date=False,
        )
        util_insights_slide = creator.create_slide(util_insights_header, footer_right_label="Weekly Account Report")
        cleaned_util_insights = {}
        for key, value in util_insights.items():
            text = str(value)
            if " WoW:" in text:
                text = text.split(" WoW:", 1)[0].strip()
            cleaned_util_insights[key] = text
        creator.add_metrics(
            util_insights_slide,
            cleaned_util_insights,
            top=2.6,
            cards_per_row=3,
            disable_change=True,
        )

    util_chart_raw = tables.get("util_chart", {})
    if isinstance(util_chart_raw, dict) and util_chart_raw:
        util_chart_header = HeaderData(
            title="Top Utilities",
            subtitle="Top performing segments by total amount",
            show_date=False,
        )
        util_chart_slide = creator.create_slide(util_chart_header, footer_right_label="Weekly Account Report")
        util_chart = ChartDataData(
            categories=util_chart_raw.get("categories", []),
            series=util_chart_raw.get("series", []),
        )
        creator.add_bar_chart(util_chart_slide, util_chart, top=1.45)

    util_table_raw = tables.get("util_table", {})
    if isinstance(util_table_raw, dict) and util_table_raw:
        util_table = _table_from_dict(util_table_raw)
        total_rows = len(util_table.rows)
        rows_per_slide = max(1, (total_rows + 1) // 2)
        table_chunks = _split_table_rows(util_table, rows_per_slide=rows_per_slide)
        for idx, chunk in enumerate(table_chunks, start=1):
            util_table_header = HeaderData(
                title="Utility Performance Table",
                subtitle=f"Full utility performance ranking (Part {idx}/{len(table_chunks)})",
                show_date=False,
            )
            util_table_slide = creator.create_slide(util_table_header, footer_right_label="Weekly Account Report")
            creator.add_table_chart(util_table_slide, chunk)

    collections_header = HeaderData(
        title="Collections & Transfers",
        subtitle="Successful, pending, and transfer totals",
        show_date=False,
    )
    collections_slide = creator.create_slide(collections_header, footer_right_label="Weekly Account Report")
    collections_table_raw = tables.get("collections_table", {})
    collections_table = _table_from_dict(collections_table_raw)
    creator.add_table_chart(collections_slide, collections_table)

    # Trend charts (monthly = last 4-5 weeks, yearly = calendar year)
    history_sorted = list(reversed(history))

    def _history_label(item: Dict[str, Any]) -> str:
        start = _parse_dt(item.get("period_start"))
        return start.strftime("%b %d") if start else ""

    def _summary_value(item: Dict[str, Any], key: str) -> float:
        summary = item.get("summary", {}) if isinstance(item.get("summary", {}), dict) else {}
        val = summary.get(key, 0)
        try:
            return float(val)
        except (TypeError, ValueError):
            return 0.0

    metric_defs = [
        ("Total Transaction Amount", "total_transaction_amount"),
        ("Active Users", "active_merchants"),
        ("Transaction Success Rate", "transaction_success_rate"),
        ("Avg Revenue / Merchant", "avg_revenue_per_merchant"),
        ("Non-Active Merchants", "non_active_merchants"),
        ("Total Transaction Count", "total_transaction_count"),
    ]

    # Build monthly (last 5 records) and yearly (calendar year) slices
    monthly_history = history_sorted[-5:] if len(history_sorted) >= 1 else []
    year = datetime.utcnow().year
    yearly_history = [
        item
        for item in history_sorted
        if (_parse_dt(item.get("period_start")) and _parse_dt(item.get("period_start")).year == year)
    ]

    def _add_trend_slide(title: str, history_items: list[Dict[str, Any]], yearly: bool = False) -> None:
        if len(history_items) < 2:
            header = HeaderData(
                title=title,
                subtitle="Not enough data yet",
                show_date=False,
            )
            slide = creator.create_slide(header, footer_right_label="Weekly Account Report")
            note = slide.shapes.add_textbox(Inches(0.9), Inches(2.5), Inches(11.5), Inches(1.0))
            ntf = note.text_frame
            ntf.text = "Not enough historical data yet to render trends."
            np = ntf.paragraphs[0]
            np.font.size = Pt(18)
            np.font.color.rgb = RGBColor(92, 92, 92)
            return

        if yearly:
            categories = []
            for item in history_items:
                start = _parse_dt(item.get("period_start"))
                categories.append(start.strftime("%b") if start else "")
        else:
            categories = [_history_label(item) for item in history_items]

        # Two charts per slide (stacked)
        chart_left = 0.9
        chart_width = 11.6
        chart_height = 2.3
        top_positions = [1.7, 4.6]

        for idx in range(0, len(metric_defs), 2):
            header = HeaderData(
                title=title,
                subtitle="Weekly trend",
                show_date=False,
            )
            slide = creator.create_slide(header, footer_right_label="Weekly Account Report")

            for offset, (label, key) in enumerate(metric_defs[idx : idx + 2]):
                top = top_positions[offset]
                values = [_summary_value(item, key) for item in history_items]

                title_box = slide.shapes.add_textbox(
                    Inches(chart_left), Inches(top - 0.25), Inches(chart_width), Inches(0.25)
                )
                ttf = title_box.text_frame
                ttf.text = label
                tp = ttf.paragraphs[0]
                tp.font.size = Pt(10)
                tp.font.bold = True
                tp.font.color.rgb = RGBColor(0, 0, 0)

                trend_chart = ChartDataData(
                    categories=categories,
                    series=[{"name": label, "values": values}],
                )
                creator.add_line_chart(
                    slide,
                    trend_chart,
                    left=chart_left,
                    top=top,
                    width=chart_width,
                    height=chart_height,
                    show_markers=True,
                )

    _add_trend_slide("Monthly KPI Trends (Last 5 Weeks)", monthly_history)
    _add_trend_slide("Yearly KPI Trends (Jan–Dec)", yearly_history, yearly=True)

    safe_report = "".join(c for c in report_name if c.isalnum() or c in ("_", "-")).strip("_")
    if not safe_report:
        safe_report = "account_report"

    timestamp_safe = timestamp.replace(":", "-").replace("T", "_")
    filename = f"{safe_report}_{timestamp_safe}.pptx"
    output_path = output_dir / filename
    prs.save(str(output_path))
    logger.info("Presentation saved", extra={"path": str(output_path)})

    outputs = {
        "presentation_path": str(output_path),
        "local_presentation_path": str(output_path),
    }
    payload = build_account_report_payload(
        report_name=report_name,
        date_range=date_range,
        tables=tables,
        outputs=outputs,
        generated_at=datetime.utcnow(),
        timezone=_env("WEEKLY_REPORT_TIMEZONE", "Africa/Lagos"),
    )
    report_history_id = save_report(payload)

    return {
        "presentation_path": str(output_path),
        "local_presentation_path": str(output_path),
        "report_history_id": report_history_id,
        "slide_count": len(prs.slides),
        "layout": "16:9",
    }


@activity.defn
def send_account_report_email(
    report_name: str,
    timestamp: str,
    presentation: Dict[str, Any],
    tables: Dict[str, Any],
) -> bool:
    try:
        to_emails = _get_account_report_recipients()
        cc_emails = _get_account_report_cc_recipients()
        if not to_emails:
            logger.error("No recipients configured in ACCOUNT_REPORT_TO_EMAILS")
            return False

        subject = f"Account Report - {timestamp}"
        body = "\n".join(
            [
                "Hello Team",
                "",
                "Kindly find attached the account report.",
                "",
                f"Report: {report_name}",
                f"Timestamp: {timestamp}",
            ]
        )

        attachments: List[Tuple[str, bytes, str]] = []
        attachment_paths = [
            presentation.get("local_presentation_path"),
            presentation.get("presentation_path"),
            tables.get("merchant_activity_report_path"),
        ]
        unique_paths: list[str] = []
        for path in attachment_paths:
            if isinstance(path, str) and path.strip() and path not in unique_paths:
                unique_paths.append(path)

        storage = StorageService.from_env()
        s3_links: list[str] = []
        uploaded_paths: set[str] = set()
        if storage:
            for path in unique_paths:
                try:
                    s3_uri = storage.upload_file(path)
                    s3_links.append(s3_uri)
                    uploaded_paths.add(path)
                except Exception as exc:
                    logger.error("Failed to upload '%s' to S3: %s", path, exc, exc_info=True)

        for path in unique_paths:
            attachment = _attachment_from_file_path(path)
            if attachment is not None:
                attachments.append(attachment)

        if s3_links:
            body = "\n".join([body, "", "S3 Links:", *s3_links])

        service = NotificationService.from_env()
        service.send_email(
            subject=subject,
            body=body,
            to_emails=to_emails,
            attachments=attachments,
            cc_emails=cc_emails,
        )

        # Cleanup local files after successful send
        cleanup_paths = [
            presentation.get("local_presentation_path"),
            tables.get("merchant_activity_report_path"),
        ]
        for path in cleanup_paths:
            try:
                if (
                    isinstance(path, str)
                    and path.strip()
                    and os.path.exists(path)
                    and (not storage or path in uploaded_paths)
                ):
                    os.remove(path)
                    logger.info("Deleted local report file: %s", path)
            except Exception as exc:
                logger.warning("Failed to delete local report file '%s': %s", path, exc)
        return True
    except Exception as exc:
        logger.error("Failed to send account report email: %s", exc, exc_info=True)
        return False
