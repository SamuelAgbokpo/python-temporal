import asyncio
import copy
import logging
import os
import time
from datetime import datetime, time as dt_time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd
from pymongo.collection import Collection
from temporalio import activity
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor

from clients.mongo_client import MongoClientManager
from clients.mysql_client import MySqlClientManager
from clients.postgres_client import PostgresClientManager
from services.growth_metrics import GrowthMetrics, calculate_wow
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
        "Using Mongo collection for Growth Report",
        extra={
            "database": _mongo_manager.database,
            "collection": collection_name,
        },
    )
    return db[collection_name]


def _get_adept_collection() -> Collection:
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env()
    db = _mongo_manager.get_database()
    collection_name = _env(
        "WEEKLY_REPORT_ADEPT_MONGODB_COLLECTION", "adept_account_items"
    )
    logger.info(
        "Using Mongo collection for Adept Accounts",
        extra={
            "database": _mongo_manager.database,
            "collection": collection_name,
        },
    )
    return db[collection_name]


def _get_cashier_remittance_collection() -> Collection:
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env()
    db = _mongo_manager.get_database()
    collection_name = _env(
        "WEEKLY_REPORT_CASHIER_MONGODB_COLLECTION", "cashier_remittance_items"
    )
    logger.info(
        "Using Mongo collection for Cashier Remittance",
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


async def _run_mysql_query(
    manager: MySqlClientManager,
    query: str,
    params: tuple[Any, ...],
    query_title: str | None = None,
) -> tuple[int, float]:
    first_line = query.strip().split('\n')[0][:50]
    title = query_title or f"MySQL Query: {first_line}..."
    logger.info("Executing: %s", title)
    start_time = time.perf_counter()
    conn = await manager.connect()
    try:
        async with conn.cursor() as cursor:
            await cursor.execute(query, params)
            row = await cursor.fetchone()
            duration = time.perf_counter() - start_time
            logger.info("Finished: %s in %.3fs", title, duration)
            if not row:
                return 0, 0.0
            return int(row[0] or 0), float(row[1] or 0)
    finally:
        conn.close()


def _execute_payment_mysql_aggregate(
    query: str,
    start: datetime,
    end: datetime,
    query_title: str | None = None,
) -> tuple[int, float]:
    return asyncio.run(_run_mysql_query(_get_payment_mysql_manager(), query, (start, end), query_title))


def _execute_postgres_aggregate(
    query: str,
    start: datetime,
    end: datetime,
    query_title: str | None = None,
) -> tuple[int, float]:
    first_line = query.strip().split('\n')[0][:50]
    title = query_title or f"Postgres Query: {first_line}..."
    logger.info("Executing: %s", title)
    start_time = time.perf_counter()
    conn = _get_postgres_connection()
    with conn.cursor() as cursor:
        cursor.execute(query, (start, end))
        row = cursor.fetchone()
    duration = time.perf_counter() - start_time
    logger.info("Finished: %s in %.3fs", title, duration)
    if not row:
        return 0, 0.0
    return int(row[0] or 0), float(row[1] or 0)


def _execute_postgres_query_all(
    query: str,
    params: tuple[Any, ...] | None = None,
    query_title: str | None = None,
) -> list[tuple[Any, ...]]:
    first_line = query.strip().split('\n')[0][:50]
    title = query_title or f"Postgres Query (all): {first_line}..."
    logger.info("Executing: %s", title)
    start_time = time.perf_counter()
    conn = _get_postgres_connection()
    with conn.cursor() as cursor:
        cursor.execute(query, params or ())
        rows = cursor.fetchall()
    duration = time.perf_counter() - start_time
    logger.info("Finished: %s in %.3fs | Returned %d rows", title, duration, len(rows))
    return list(rows)


_user_mgt_mysql_manager: MySqlClientManager | None = None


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


async def _run_mysql_query_all(
    manager: MySqlClientManager,
    query: str,
    params: tuple[Any, ...] | None = None,
    query_title: str | None = None,
) -> list[tuple[Any, ...]]:
    first_line = query.strip().split('\n')[0][:50]
    title = query_title or f"MySQL Query (all): {first_line}..."
    logger.info("Executing: %s", title)
    start_time = time.perf_counter()
    conn = await manager.connect()
    try:
        async with conn.cursor() as cursor:
            await cursor.execute(query, params or ())
            rows = await cursor.fetchall()
            duration = time.perf_counter() - start_time
            logger.info("Finished: %s in %.3fs | Returned %d rows", title, duration, len(rows))
            return list(rows)
    finally:
        conn.close()


def _execute_user_mgt_mysql_query_all(
    query: str,
    params: tuple[Any, ...] | None = None,
    query_title: str | None = None,
) -> list[tuple[Any, ...]]:
    return asyncio.run(_run_mysql_query_all(_get_user_mgt_mysql_manager(), query, params, query_title))


def _aggregate_channel_results(daily_lists, key_field="category"):
    aggregated = {}
    for day_res in daily_lists:
        for item in day_res:
            key = item.get(key_field)
            if key not in aggregated:
                aggregated[key] = {
                    key_field: key,
                    "totalAmount": 0.0,
                    "totalCommission": 0.0,
                    "transactionCount": 0,
                }
            aggregated[key]["totalAmount"] += float(item.get("totalAmount") or 0.0)
            aggregated[key]["totalCommission"] += float(item.get("totalCommission") or 0.0)
            if "transactionCount" in item:
                aggregated[key]["transactionCount"] += int(item.get("transactionCount") or 0)
    return list(aggregated.values())


def _aggregate_generated_accounts(daily_lists):
    aggregated = {}
    for day_res in daily_lists:
        for item in day_res:
            gen = item.get("_id")
            if gen not in aggregated:
                aggregated[gen] = {"_id": gen, "count": 0}
            aggregated[gen]["count"] += int(item.get("count") or 0)
    return list(aggregated.values())


def _aggregate_active_accounts_total(daily_lists):
    all_accounts = set()
    for day_res in daily_lists:
        for item in day_res:
            accts = item.get("active_accounts", [])
            all_accounts.update(accts)
    return [{"active_accounts": list(all_accounts)}]


def _aggregate_active_accounts_by_service(daily_lists):
    services_map = {}
    for day_res in daily_lists:
        for item in day_res:
            service = item.get("service")
            accts = item.get("active_accounts", [])
            if service not in services_map:
                services_map[service] = set()
            services_map[service].update(accts)
    return [
        {"service": s, "active_accounts": list(accts)}
        for s, accts in services_map.items()
    ]


def _aggregate_transactions_by_disco(daily_lists):
    services_map = {}
    for day_res in daily_lists:
        for item in day_res:
            service = item.get("service")
            if service not in services_map:
                services_map[service] = {
                    "service": service,
                    "totalAmount": 0.0,
                    "totalCommission": 0.0,
                    "count": 0,
                    "utils": {}
                }
            s_data = services_map[service]
            s_data["totalAmount"] += float(item.get("totalAmount") or 0.0)
            s_data["totalCommission"] += float(item.get("totalCommission") or 0.0)
            s_data["count"] += int(item.get("count") or 0)
            
            for u in item.get("util", []):
                u_name = u.get("util")
                if u_name not in s_data["utils"]:
                    s_data["utils"][u_name] = {
                        "util": u_name,
                        "totalAmount": 0.0,
                        "totalCommission": 0.0,
                        "count": 0
                    }
                u_data = s_data["utils"][u_name]
                u_data["totalAmount"] += float(u.get("totalAmount") or 0.0)
                u_data["totalCommission"] += float(u.get("totalCommission") or 0.0)
                u_data["count"] += int(u.get("count") or 0)
                
    output = []
    for s_name, s_data in services_map.items():
        output.append({
            "payment_method": "adept",
            "service": s_name,
            "totalAmount": s_data["totalAmount"],
            "totalCommission": s_data["totalCommission"],
            "count": s_data["count"],
            "util": list(s_data["utils"].values())
        })
    return output


def _aggregate_provider_performance(daily_lists):
    services_map = {}
    for day_res in daily_lists:
        for item in day_res:
            service = item.get("service")
            if service not in services_map:
                services_map[service] = {
                    "service": service,
                    "totalAmount": 0.0,
                    "totalCommission": 0.0,
                    "count": 0,
                    "providers": {}
                }
            s_data = services_map[service]
            s_data["totalAmount"] += float(item.get("totalAmount") or 0.0)
            s_data["totalCommission"] += float(item.get("totalCommission") or 0.0)
            s_data["count"] += int(item.get("count") or 0)
            
            for p in item.get("api_used", []):
                p_name = p.get("provider")
                if p_name not in s_data["providers"]:
                    s_data["providers"][p_name] = {
                        "provider": p_name,
                        "totalAmount": 0.0,
                        "totalCommission": 0.0,
                        "count": 0
                    }
                p_data = s_data["providers"][p_name]
                p_data["totalAmount"] += float(p.get("totalAmount") or 0.0)
                p_data["totalCommission"] += float(p.get("totalCommission") or 0.0)
                p_data["count"] += int(p.get("count") or 0)
                
    output = []
    for s_name, s_data in services_map.items():
        output.append({
            "payment_method": "adept",
            "service": s_name,
            "totalAmount": s_data["totalAmount"],
            "totalCommission": s_data["totalCommission"],
            "count": s_data["count"],
            "api_used": list(s_data["providers"].values())
        })
    return output


def _aggregate_cashier_health(daily_lists):
    statuses = {}
    for day_res in daily_lists:
        for item in day_res:
            status = item.get("payment_status")
            if status not in statuses:
                statuses[status] = {
                    "payment_status": status,
                    "count": 0,
                    "total_remitted_sum": 0.0,
                    "total_expected_sum": 0.0
                }
            statuses[status]["count"] += int(item.get("count") or 0)
            statuses[status]["total_remitted_sum"] += float(item.get("total_remitted_sum") or 0.0)
            statuses[status]["total_expected_sum"] += float(item.get("total_expected_sum") or 0.0)
    return sorted(list(statuses.values()), key=lambda x: x["payment_status"])


def _aggregate_daily_results(daily_lists: list[list[dict[str, Any]]], title: str) -> list[dict[str, Any]]:
    if not daily_lists:
        return []
    
    first_non_empty = None
    for lst in daily_lists:
        if lst:
            first_non_empty = lst
            break
            
    if not first_non_empty:
        return []
        
    first_row = first_non_empty[0]
    title_lower = title.lower()
    
    if "platform volume" in title_lower or "category" in first_row:
        return _aggregate_channel_results(daily_lists, key_field="category")
        
    elif "channel volume" in title_lower or ("platform" in first_row and "totalAmount" in first_row):
        return _aggregate_channel_results(daily_lists, key_field="platform")
        
    elif "generated accounts" in title_lower or ("_id" in first_row and "count" in first_row and not "payment_status" in first_row):
        return _aggregate_generated_accounts(daily_lists)
        
    elif "active accounts total" in title_lower or ("active_accounts" in first_row and not "service" in first_row):
        return _aggregate_active_accounts_total(daily_lists)
        
    elif "active accounts by service" in title_lower or ("active_accounts" in first_row and "service" in first_row):
        return _aggregate_active_accounts_by_service(daily_lists)
        
    elif "disco volume" in title_lower or "util" in first_row:
        return _aggregate_transactions_by_disco(daily_lists)
        
    elif "provider performance" in title_lower or "api_used" in first_row:
        return _aggregate_provider_performance(daily_lists)
        
    elif "cashier remittance" in title_lower or "payment_status" in first_row:
        return _aggregate_cashier_health(daily_lists)
        
    logger.warning("Unknown pipeline structure for aggregation: %s. Defaulting to flatten.", title)
    flat_results = []
    for lst in daily_lists:
        flat_results.extend(lst)
    return flat_results


def _execute_mongo_pipeline_daily(
    collection: Collection,
    pipeline: list[dict[str, Any]],
    query_title: str | None = None,
) -> list[dict[str, Any]]:
    title = query_title or f"Mongo pipeline on '{collection.name}'"
    
    match_stage = pipeline[0].get("$match", {}) if pipeline else {}
    date_field = None
    for field in ("date_created", "created_at", "createdAt"):
        if field in match_stage:
            date_field = field
            break
            
    if not date_field:
        logger.info("Executing (one-shot): %s", title)
        start_time = time.perf_counter()
        results = list(collection.aggregate(pipeline, allowDiskUse=True))
        duration = time.perf_counter() - start_time
        logger.info("Finished (one-shot): %s in %.3fs | Returned %d rows", title, duration, len(results))
        final_results = []
        for item in results:
            if "active_accounts" in item:
                if "service" in item:
                    final_results.append({
                        "service": item.get("service"),
                        "count": len(item.get("active_accounts", []))
                    })
                else:
                    final_results.append({
                        "count": len(item.get("active_accounts", []))
                    })
            else:
                final_results.append(item)
        return final_results

    gte_val = match_stage[date_field].get("$gte")
    lt_val = match_stage[date_field].get("$lt")
    
    if isinstance(gte_val, str):
        start_dt = datetime.strptime(gte_val, "%Y-%m-%d %H:%M:%S")
    else:
        start_dt = gte_val

    if isinstance(lt_val, str):
        end_dt = datetime.strptime(lt_val, "%Y-%m-%d %H:%M:%S")
    else:
        end_dt = lt_val

    duration = end_dt - start_dt
    
    if duration.days <= 1:
        logger.info("Executing (one-shot, <=1 day): %s", title)
        start_time = time.perf_counter()
        results = list(collection.aggregate(pipeline, allowDiskUse=True))
        duration_sec = time.perf_counter() - start_time
        logger.info("Finished (one-shot, <=1 day): %s in %.3fs | Returned %d rows", title, duration_sec, len(results))
        final_results = []
        for item in results:
            if "active_accounts" in item:
                if "service" in item:
                    final_results.append({
                        "service": item.get("service"),
                        "count": len(item.get("active_accounts", []))
                    })
                else:
                    final_results.append({
                        "count": len(item.get("active_accounts", []))
                    })
            else:
                final_results.append(item)
        return final_results

    logger.info("Executing %s split daily from %s to %s", title, start_dt, end_dt)
    daily_pipelines = []
    current_dt = start_dt
    
    while current_dt < end_dt:
        next_dt = min(current_dt + timedelta(days=1), end_dt)
        
        daily_pipeline = copy.deepcopy(pipeline)
        daily_match = daily_pipeline[0]["$match"]
        
        if isinstance(gte_val, str):
            daily_match[date_field] = {
                "$gte": current_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "$lt": next_dt.strftime("%Y-%m-%d %H:%M:%S"),
            }
        else:
            daily_match[date_field] = {
                "$gte": current_dt,
                "$lt": next_dt,
            }
            
        daily_pipelines.append(daily_pipeline)
        current_dt = next_dt

    import concurrent.futures
    start_time = time.perf_counter()
    
    def _run_agg(pipe):
        return list(collection.aggregate(pipe, allowDiskUse=True))

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(daily_pipelines)) as executor:
        futures = [executor.submit(_run_agg, pipe) for pipe in daily_pipelines]
        daily_results = [f.result() for f in futures]
        
    aggregated_results = _aggregate_daily_results(daily_results, title)
    
    final_results = []
    for item in aggregated_results:
        if "active_accounts" in item:
            if "service" in item:
                final_results.append({
                    "service": item.get("service"),
                    "count": len(item.get("active_accounts", []))
                })
            else:
                final_results.append({
                    "count": len(item.get("active_accounts", []))
                })
        else:
            final_results.append(item)
            
    total_duration = time.perf_counter() - start_time
    logger.info("Finished: %s (daily aggregated) in %.3fs | Returned %d rows", title, total_duration, len(final_results))
    return final_results


def _execute_mongo_pipeline(
    pipeline: list[dict[str, Any]],
    query_title: str | None = None,
) -> list[dict[str, Any]]:
    return _execute_mongo_pipeline_daily(_get_mongo_collection(), pipeline, query_title)


def _execute_adept_mongo_pipeline(
    pipeline: list[dict[str, Any]],
    query_title: str | None = None,
) -> list[dict[str, Any]]:
    return _execute_mongo_pipeline_daily(_get_adept_collection(), pipeline, query_title)


def _execute_cashier_mongo_pipeline(
    pipeline: list[dict[str, Any]],
    query_title: str | None = None,
) -> list[dict[str, Any]]:
    return _execute_mongo_pipeline_daily(_get_cashier_remittance_collection(), pipeline, query_title)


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


def _get_growth_report_recipients() -> list[str]:
    raw = _env("GROWTH_REPORT_TO_EMAILS") or _env("WEEKLY_REPORT_ZOHO_TO_EMAILS")
    return [email.strip() for email in raw.split(",") if email.strip()]


def _get_growth_report_cc_recipients() -> list[str]:
    raw = (
        _env("GROWTH_REPORT_CC_EMAILS")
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


def _format_period(start_raw: str, end_raw: str) -> str:
    try:
        start_dt = datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S")
        end_dt = datetime.strptime(end_raw, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return f"{start_raw} to {end_raw}".strip()
    if start_dt.year == end_dt.year:
        return f"Week of {start_dt.strftime('%b %d')}–{end_dt.strftime('%b %d, %Y')}"
    return f"Week of {start_dt.strftime('%b %d, %Y')}–{end_dt.strftime('%b %d, %Y')}"


@activity.defn
def get_growth_week_range() -> Dict[str, Tuple[str, str]]:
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
    weekday = today.weekday()
    # Weekly reporting matches Monday to Monday of the completed week
    end_date = today - timedelta(days=weekday)
    start_date = end_date - timedelta(days=7)
    if tz is None:
        start_dt = datetime.combine(start_date, dt_time.min).astimezone()
        end_dt = datetime.combine(end_date, dt_time.min).astimezone()
    else:
        start_dt = datetime.combine(start_date, dt_time.min, tzinfo=tz)
        end_dt = datetime.combine(end_date, dt_time.min, tzinfo=tz)
    logger.info(
        "Computed growth week range",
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
def build_growth_weekly_tables(
    date_range: Dict[str, Tuple[str, str]]
) -> Dict[str, Any]:
    start_raw, end_raw = date_range["week"]
    logger.info(
        "Building growth weekly tables",
        extra={"start": start_raw, "end": end_raw},
    )
    start = datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S")
    end = datetime.strptime(end_raw, "%Y-%m-%d %H:%M:%S")

    metrics = GrowthMetrics(
        mongo_executor=_execute_mongo_pipeline,
        mysql_executor=_execute_user_mgt_mysql_query_all,
        postgres_executor=_execute_postgres_query_all,
    )

    history = fetch_report_history("growth", limit=60)
    platform_results = metrics.get_platform_volume_metrics(start, end, history)
    funding_results = metrics.get_merchant_funding_metrics(start, end, history)
    login_results = metrics.get_merchant_login_metrics(start, end, history)
    adept_results = metrics.get_adept_growth_metrics(
        start=start,
        end=end,
        history=history,
        adept_executor=_execute_adept_mongo_pipeline,
        mongo_executor=_execute_mongo_pipeline,
    )
    adept_channel_results = metrics.get_adept_channel_metrics(
        start=start,
        end=end,
        history=history,
        mongo_executor=_execute_mongo_pipeline,
    )
    adept_disco_results = metrics.get_adept_disco_metrics(
        start=start,
        end=end,
        history=history,
        mongo_executor=_execute_mongo_pipeline,
    )
    adept_provider_results = metrics.get_adept_provider_metrics(
        start=start,
        end=end,
        history=history,
        mongo_executor=_execute_mongo_pipeline,
    )
    cashier_results = metrics.get_cashier_health_metrics(
        start=start,
        end=end,
        history=history,
        cashier_executor=_execute_cashier_mongo_pipeline,
    )

    report_dir = Path(
        os.getenv("WEEKLY_REPORT_PPT_OUTPUT_DIR")
        or os.getenv("NEWSLETTER_PPT_OUTPUT_DIR", "generated_reports")
    ).expanduser().resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    report_filename = f"growth_report_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}.xlsx"
    report_path = _unique_path(report_dir / report_filename)

    df_platform = pd.DataFrame(platform_results["table"].rows, columns=platform_results["table"].headers)
    df_funding = pd.DataFrame(funding_results["table"].rows, columns=funding_results["table"].headers)
    df_login = pd.DataFrame(login_results["table"].rows, columns=login_results["table"].headers)
    df_adept = pd.DataFrame(adept_results["table"].rows, columns=adept_results["table"].headers)
    df_adept_channel = pd.DataFrame(adept_channel_results["table"].rows, columns=adept_channel_results["table"].headers)
    df_adept_disco = pd.DataFrame(adept_disco_results["table"].rows, columns=adept_disco_results["table"].headers)
    df_adept_provider = pd.DataFrame(adept_provider_results["table"].rows, columns=adept_provider_results["table"].headers)
    df_cashier = pd.DataFrame(cashier_results["table"].rows, columns=cashier_results["table"].headers)
    with pd.ExcelWriter(report_path, engine="openpyxl") as writer:
        df_platform.to_excel(writer, sheet_name="Platform Volumes", index=False)
        df_funding.to_excel(writer, sheet_name="Merchant Funding", index=False)
        df_login.to_excel(writer, sheet_name="Merchant Logins", index=False)
        df_adept.to_excel(writer, sheet_name="Adept Account Growth", index=False)
        df_adept_channel.to_excel(writer, sheet_name="Adept Channel Growth", index=False)
        df_adept_disco.to_excel(writer, sheet_name="Adept DisCo Growth", index=False)
        df_adept_provider.to_excel(writer, sheet_name="Adept Provider Performance", index=False)
        df_cashier.to_excel(writer, sheet_name="Cashier Health", index=False)

    logger.info("Growth weekly tables built and Excel output generated", extra={"path": str(report_path)})
    
    combined_summary = {}
    combined_summary.update(platform_results["summary"])
    combined_summary.update(funding_results["summary"])
    combined_summary.update(login_results["summary"])
    combined_summary.update(adept_results["summary"])
    combined_summary.update(adept_channel_results["summary"])
    combined_summary.update(adept_disco_results["summary"])
    combined_summary.update(adept_provider_results["summary"])
    combined_summary.update(cashier_results["summary"])

    return {
        "platform_volume_chart": {
            "categories": platform_results["chart"].categories,
            "series": platform_results["chart"].series,
        },
        "platform_volume_table": _table_to_dict(platform_results["table"]),
        "merchant_funding_chart": {
            "categories": funding_results["chart"].categories,
            "series": funding_results["chart"].series,
        },
        "merchant_funding_table": _table_to_dict(funding_results["table"]),
        "merchant_funding_kpis": funding_results["kpis"],
        "merchant_login_chart": {
            "categories": login_results["chart"].categories,
            "series": login_results["chart"].series,
        },
        "merchant_login_table": _table_to_dict(login_results["table"]),
        "merchant_login_kpis": login_results["kpis"],
        "adept_growth_chart": {
            "categories": adept_results["chart"].categories,
            "series": adept_results["chart"].series,
        },
        "adept_growth_table": _table_to_dict(adept_results["table"]),
        "adept_growth_kpis": adept_results["kpis"],
        "adept_channel_chart": {
            "categories": adept_channel_results["chart"].categories,
            "series": adept_channel_results["chart"].series,
        },
        "adept_channel_table": _table_to_dict(adept_channel_results["table"]),
        "adept_channel_kpis": adept_channel_results["kpis"],
        "adept_disco_chart": {
            "categories": adept_disco_results["chart"].categories,
            "series": adept_disco_results["chart"].series,
        },
        "adept_disco_table": _table_to_dict(adept_disco_results["table"]),
        "adept_disco_kpis": adept_disco_results["kpis"],
        "adept_provider_chart": {
            "categories": adept_provider_results["chart"].categories,
            "series": adept_provider_results["chart"].series,
        },
        "adept_provider_table": _table_to_dict(adept_provider_results["table"]),
        "adept_provider_kpis": adept_provider_results["kpis"],
        "cashier_health_chart": {
            "categories": cashier_results["chart"].categories,
            "series": cashier_results["chart"].series,
        },
        "cashier_health_table": _table_to_dict(cashier_results["table"]),
        "cashier_health_kpis": cashier_results["kpis"],
        "summary": combined_summary,
        "date_range": date_range,
        "growth_report_excel_path": str(report_path),
    }


def _add_no_data_placeholder(slide, left: float, top: float, width: float, height: float):
    txBox = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = "No transactional data available for this period."
    p.font.size = Pt(12)
    p.font.color.rgb = RGBColor(128, 128, 128)


def _format_short_currency(val: float) -> str:
    if val >= 1_000_000_000:
        formatted = f"{val / 1_000_000_000:.2f}"
        if formatted.endswith(".00"):
            formatted = formatted[:-3]
        elif formatted.endswith("0"):
            formatted = formatted[:-1]
        return f"₦{formatted}B"
    elif val >= 1_000_000:
        formatted = f"{val / 1_000_000:.2f}"
        if formatted.endswith(".00"):
            formatted = formatted[:-3]
        elif formatted.endswith("0"):
            formatted = formatted[:-1]
        return f"₦{formatted}M"
    elif val >= 1_000:
        formatted = f"{val / 1_000:.2f}"
        if formatted.endswith(".00"):
            formatted = formatted[:-3]
        elif formatted.endswith("0"):
            formatted = formatted[:-1]
        return f"₦{formatted}K"
    else:
        return f"₦{val:.0f}"


@activity.defn
def generate_growth_presentation(
    report_name: str,
    timestamp: str,
    date_range: Dict[str, Tuple[str, str]],
    tables: Dict[str, Any],
) -> Dict[str, Any]:
    logger.info(
        "Generating growth report presentation",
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

    template_name = _env("GROWTH_REPORT_TEMPLATE_NAME", "GrowthPresentation1.pptx")
    prs = SlideCreator.create_presentation_with_template_cover(template_name=template_name)
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    creator = SlideCreator(prs)

    week = date_range.get("week", ("", ""))
    report_period = _format_period(week[0], week[1])

    # Extract KPI details for cover card display
    summary = tables.get("summary", {})
    plat_vol = summary.get("platform_volume", {})
    total_this_week = sum(metrics.get("this_week", 0.0) for metrics in plat_vol.values())
    total_last_week = sum(metrics.get("last_week", 0.0) for metrics in plat_vol.values())
    vol_wow = calculate_wow(total_this_week, total_last_week)

    funding_kpis = tables.get("merchant_funding_kpis", {})
    funded_val = funding_kpis.get("Total Funded Merchants", "0")

    login_kpis = tables.get("merchant_login_kpis", {})
    login_val = login_kpis.get("Total Merchant Logins", "0")

    def clean_kpi(val: str) -> str:
        return val.split(" WoW:")[0].strip()

    def get_trend(val: str) -> str:
        if "Trend:" in val:
            return val.split("Trend:")[-1].strip()
        return ""

    # Basic cover slide customizers
    creator.customize_template_cover(
        reporting_period=report_period,
        kpi_cards=[
            CoverKpiCardData(label="Total Platform Volume", value=f"{_format_short_currency(total_this_week)} {vol_wow}"),
            CoverKpiCardData(label="Active Merchants", value=f"{clean_kpi(funded_val)} {get_trend(funded_val)}"),
            CoverKpiCardData(label="Merchant Logins", value=f"{clean_kpi(login_val)} {get_trend(login_val)}"),
        ],
        header_label="WEEKLY GROWTH REPORT",
        brand_title="Accelerate Growth Report",
        report_title="Weekly Platform Growth & Adoption",
        report_description="Analysis of platforms, customer growth, and weekly transactional volume segments",
    )

    # 1. Slide: Merchant Transaction Volume by Platform
    header = HeaderData(
        title="Merchant Transaction Volume by Platform",
        subtitle="Stacked transaction volumes over 4 weeks alongside WoW channel performance",
        show_date=True,
    )
    slide = creator.create_slide(header, footer_right_label="Weekly Growth Report")

    # Add Stacked Column Chart on the Left
    chart_raw = tables.get("platform_volume_chart", {})
    if chart_raw and chart_raw.get("categories"):
        chart_data = ChartDataData(
            categories=chart_raw.get("categories", []),
            series=chart_raw.get("series", []),
        )
        creator.add_stacked_bar_chart(
            slide,
            chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
        )
    else:
        _add_no_data_placeholder(slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add WoW Table beside it on the Right
    table_raw = tables.get("platform_volume_table", {})
    if table_raw and table_raw.get("rows"):
        table_data = _table_from_dict(table_raw)
        creator.add_table_chart(
            slide,
            table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(slide, left=7.0, top=2.5, width=5.8, height=2.0)

    # 2. Slide: Funded vs Unfunded Merchants
    funding_header = HeaderData(
        title="Funded vs Unfunded Merchants",
        subtitle="100% stacked funding split over 4 weeks alongside WoW performance statistics",
        show_date=True,
    )
    funding_slide = creator.create_slide(funding_header, footer_right_label="Weekly Growth Report")

    # Add 100% Stacked Bar Chart on the Left
    funding_chart_raw = tables.get("merchant_funding_chart", {})
    if funding_chart_raw and funding_chart_raw.get("categories"):
        funding_chart_data = ChartDataData(
            categories=funding_chart_raw.get("categories", []),
            series=funding_chart_raw.get("series", []),
        )
        creator.add_percent_stacked_bar_chart(
            funding_slide,
            funding_chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
        )
    else:
        _add_no_data_placeholder(funding_slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add Table beside it on the Right
    funding_table_raw = tables.get("merchant_funding_table", {})
    if funding_table_raw and funding_table_raw.get("rows"):
        funding_table_data = _table_from_dict(funding_table_raw)
        creator.add_table_chart(
            funding_slide,
            funding_table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(funding_slide, left=7.0, top=2.5, width=5.8, height=2.0)

    # 3. Slide: Merchant Login Activity
    login_header = HeaderData(
        title="Merchant Login Activity",
        subtitle="Weekly login count of unique merchant users over 4 weeks",
        show_date=True,
    )
    login_slide = creator.create_slide(login_header, footer_right_label="Weekly Growth Report")

    # Add Line Chart on the Left
    login_chart_raw = tables.get("merchant_login_chart", {})
    if login_chart_raw and login_chart_raw.get("categories"):
        login_chart_data = ChartDataData(
            categories=login_chart_raw.get("categories", []),
            series=login_chart_raw.get("series", []),
        )
        creator.add_line_chart(
            login_slide,
            login_chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
            show_markers=True,
            show_data_labels=True,
        )
    else:
        _add_no_data_placeholder(login_slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add Table beside it on the Right
    login_table_raw = tables.get("merchant_login_table", {})
    if login_table_raw and login_table_raw.get("rows"):
        login_table_data = _table_from_dict(login_table_raw)
        creator.add_table_chart(
            login_slide,
            login_table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(login_slide, left=7.0, top=2.5, width=5.8, height=2.0)

    # 4. Slide: Adept Account Growth
    adept_header = HeaderData(
        title="Adept Account Growth",
        subtitle="Generated accounts vs unique active transacting accounts over 4 weeks",
        show_date=True,
    )
    adept_slide = creator.create_slide(adept_header, footer_right_label="Weekly Growth Report")

    # Add Dual Line Chart on the Left
    adept_chart_raw = tables.get("adept_growth_chart", {})
    if adept_chart_raw and adept_chart_raw.get("categories"):
        adept_chart_data = ChartDataData(
            categories=adept_chart_raw.get("categories", []),
            series=adept_chart_raw.get("series", []),
        )
        creator.add_line_chart(
            adept_slide,
            adept_chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
            show_markers=True,
            show_data_labels=True,
        )
    else:
        _add_no_data_placeholder(adept_slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add Table beside it on the Right
    adept_table_raw = tables.get("adept_growth_table", {})
    if adept_table_raw and adept_table_raw.get("rows"):
        adept_table_data = _table_from_dict(adept_table_raw)
        creator.add_table_chart(
            adept_slide,
            adept_table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(adept_slide, left=7.0, top=2.5, width=5.8, height=2.0)

    # 5. Slide: Adept Accounts by Channel
    adept_channel_header = HeaderData(
        title="Adept Accounts by Channel",
        subtitle="Adept transactions by channel ranked highest to lowest for this week",
        show_date=True,
    )
    adept_channel_slide = creator.create_slide(adept_channel_header, footer_right_label="Weekly Growth Report")

    # Add Horizontal Bar Chart on the Left
    adept_channel_chart_raw = tables.get("adept_channel_chart", {})
    if adept_channel_chart_raw and adept_channel_chart_raw.get("categories"):
        adept_channel_chart_data = ChartDataData(
            categories=adept_channel_chart_raw.get("categories", []),
            series=adept_channel_chart_raw.get("series", []),
        )
        creator.add_horizontal_bar_chart(
            adept_channel_slide,
            adept_channel_chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
        )
    else:
        _add_no_data_placeholder(adept_channel_slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add Table beside it on the Right
    adept_channel_table_raw = tables.get("adept_channel_table", {})
    if adept_channel_table_raw and adept_channel_table_raw.get("rows"):
        adept_channel_table_data = _table_from_dict(adept_channel_table_raw)
        creator.add_table_chart(
            adept_channel_slide,
            adept_channel_table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(adept_channel_slide, left=7.0, top=2.5, width=5.8, height=2.0)

    # 6. Slide: Transactions by DisCo
    adept_disco_header = HeaderData(
        title="Transactions by DisCo",
        subtitle="Adept transactions by DisCo ranked highest to lowest for this week",
        show_date=True,
    )
    adept_disco_slide = creator.create_slide(adept_disco_header, footer_right_label="Weekly Growth Report")

    # Add Horizontal Bar Chart on the Left
    adept_disco_chart_raw = tables.get("adept_disco_chart", {})
    if adept_disco_chart_raw and adept_disco_chart_raw.get("categories"):
        adept_disco_chart_data = ChartDataData(
            categories=adept_disco_chart_raw.get("categories", []),
            series=adept_disco_chart_raw.get("series", []),
        )
        creator.add_horizontal_bar_chart(
            adept_disco_slide,
            adept_disco_chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
        )
    else:
        _add_no_data_placeholder(adept_disco_slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add Table beside it on the Right
    adept_disco_table_raw = tables.get("adept_disco_table", {})
    if adept_disco_table_raw and adept_disco_table_raw.get("rows"):
        adept_disco_table_data = _table_from_dict(adept_disco_table_raw)
        creator.add_table_chart(
            adept_disco_slide,
            adept_disco_table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(adept_disco_slide, left=7.0, top=2.5, width=5.8, height=2.0)

    # 7. Slide: Service Provider Performance
    adept_provider_header = HeaderData(
        title="Service Provider Performance",
        subtitle="Adept transaction performance by service provider ranked by volume",
        show_date=True,
    )
    adept_provider_slide = creator.create_slide(adept_provider_header, footer_right_label="Weekly Growth Report")

    # Add Horizontal Bar Chart on the Left
    adept_provider_chart_raw = tables.get("adept_provider_chart", {})
    if adept_provider_chart_raw and adept_provider_chart_raw.get("categories"):
        adept_provider_chart_data = ChartDataData(
            categories=adept_provider_chart_raw.get("categories", []),
            series=adept_provider_chart_raw.get("series", []),
        )
        creator.add_horizontal_bar_chart(
            adept_provider_slide,
            adept_provider_chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
        )
    else:
        _add_no_data_placeholder(adept_provider_slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add Table beside it on the Right
    adept_provider_table_raw = tables.get("adept_provider_table", {})
    if adept_provider_table_raw and adept_provider_table_raw.get("rows"):
        adept_provider_table_data = _table_from_dict(adept_provider_table_raw)
        creator.add_table_chart(
            adept_provider_slide,
            adept_provider_table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(adept_provider_slide, left=7.0, top=2.5, width=5.8, height=2.0)

    # 8. Slide: Cashier Health (Pending Remittance)
    cashier_header = HeaderData(
        title="Cashier Health",
        subtitle="Weekly pending remittance outstanding amount over 4 weeks alongside WoW comparison",
        show_date=True,
    )
    cashier_slide = creator.create_slide(cashier_header, footer_right_label="Weekly Growth Report")

    # Add Line Chart on the Left
    cashier_chart_raw = tables.get("cashier_health_chart", {})
    if cashier_chart_raw and cashier_chart_raw.get("categories"):
        cashier_chart_data = ChartDataData(
            categories=cashier_chart_raw.get("categories", []),
            series=cashier_chart_raw.get("series", []),
        )
        creator.add_line_chart(
            cashier_slide,
            cashier_chart_data,
            left=0.5,
            top=1.8,
            width=6.0,
            height=4.8,
            show_markers=True,
            show_data_labels=True,
        )
    else:
        _add_no_data_placeholder(cashier_slide, left=0.5, top=2.5, width=6.0, height=2.0)

    # Add Table beside it on the Right
    cashier_table_raw = tables.get("cashier_health_table", {})
    if cashier_table_raw and cashier_table_raw.get("rows"):
        cashier_table_data = _table_from_dict(cashier_table_raw)
        creator.add_table_chart(
            cashier_slide,
            cashier_table_data,
            left=7.0,
            top=2.2,
            width=5.8,
            height=3.5,
        )
    else:
        _add_no_data_placeholder(cashier_slide, left=7.0, top=2.5, width=5.8, height=2.0)

    safe_report = "".join(c for c in report_name if c.isalnum() or c in ("_", "-")).strip("_")
    if not safe_report:
        safe_report = "growth_report"

    timestamp_safe = timestamp.replace(":", "-").replace("T", "_")
    filename = f"{safe_report}_{timestamp_safe}.pptx"
    output_path = output_dir / filename
    prs.save(str(output_path))
    logger.info("Growth presentation saved", extra={"path": str(output_path)})

    outputs = {
        "presentation_path": str(output_path),
        "local_presentation_path": str(output_path),
    }

    # Save to Mongo report history
    payload = {
        "report_type": "growth",
        "report_name": report_name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "period_start": week[0],
        "period_end": week[1],
        "timezone": _env("WEEKLY_REPORT_TIMEZONE", "Africa/Lagos"),
        "version": "v1",
        "summary": tables.get("summary", {}),
        "raw": {
            "platform_volume_chart": tables.get("platform_volume_chart"),
            "platform_volume_table": tables.get("platform_volume_table"),
            "merchant_funding_chart": tables.get("merchant_funding_chart"),
            "merchant_funding_table": tables.get("merchant_funding_table"),
            "merchant_funding_kpis": tables.get("merchant_funding_kpis"),
            "merchant_login_chart": tables.get("merchant_login_chart"),
            "merchant_login_table": tables.get("merchant_login_table"),
            "merchant_login_kpis": tables.get("merchant_login_kpis"),
            "adept_growth_chart": tables.get("adept_growth_chart"),
            "adept_growth_table": tables.get("adept_growth_table"),
            "adept_growth_kpis": tables.get("adept_growth_kpis"),
            "adept_channel_chart": tables.get("adept_channel_chart"),
            "adept_channel_table": tables.get("adept_channel_table"),
            "adept_channel_kpis": tables.get("adept_channel_kpis"),
            "adept_disco_chart": tables.get("adept_disco_chart"),
            "adept_disco_table": tables.get("adept_disco_table"),
            "adept_disco_kpis": tables.get("adept_disco_kpis"),
            "adept_provider_chart": tables.get("adept_provider_chart"),
            "adept_provider_table": tables.get("adept_provider_table"),
            "adept_provider_kpis": tables.get("adept_provider_kpis"),
            "cashier_health_chart": tables.get("cashier_health_chart"),
            "cashier_health_table": tables.get("cashier_health_table"),
            "cashier_health_kpis": tables.get("cashier_health_kpis"),
        },
        "outputs": {
            "presentation_path": str(output_path),
            "local_presentation_path": str(output_path),
            "growth_report_excel_path": tables.get("growth_report_excel_path"),
        },
    }
    report_history_id = save_report(payload)

    return {
        "presentation_path": str(output_path),
        "local_presentation_path": str(output_path),
        "report_history_id": report_history_id,
        "slide_count": len(prs.slides),
        "layout": "16:9",
    }


@activity.defn
def send_growth_report_email(
    report_name: str,
    timestamp: str,
    presentation: Dict[str, Any],
    tables: Dict[str, Any],
) -> bool:
    try:
        to_emails = _get_growth_report_recipients()
        cc_emails = _get_growth_report_cc_recipients()
        if not to_emails:
            logger.error("No recipients configured in GROWTH_REPORT_TO_EMAILS")
            return False

        subject = f"Weekly Growth Report - {timestamp}"
        body = "\n".join(
            [
                "Hello Team,",
                "",
                "Kindly find attached the weekly growth report.",
                "",
                f"Report: {report_name}",
                f"Timestamp: {timestamp}",
            ]
        )

        attachments: List[Tuple[str, bytes, str]] = []
        attachment_paths = [
            presentation.get("local_presentation_path"),
            presentation.get("presentation_path"),
            tables.get("growth_report_excel_path"),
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
            tables.get("growth_report_excel_path"),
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
        logger.error("Failed to send growth report email: %s", exc, exc_info=True)
        return False
