import asyncio
import logging
import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any, Dict, Tuple

import psycopg2
from temporalio import activity

from clients.mongo_client import MongoClientManager
from clients.mysql_client import MySqlClientManager
from clients.postgres_client import PostgresClientManager
from repositories.md_mongo_queries import get_md_mongo_pipeline
from repositories.md_mysql_queries import get_md_mysql_queries
from repositories.md_postgres_queries import get_md_postgres_queries
from services.md_metrics import MDMetrics
from services.slack_formatter import SlackFormatter
from services.notification_service import NotificationService

logger = logging.getLogger(__name__)

_mongo_manager: MongoClientManager | None = None
_postgres_manager: PostgresClientManager | None = None
_payment_mysql_manager: MySqlClientManager | None = None


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _get_mongo_collection():
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env()
    db = _mongo_manager.get_database()
    collection_name = _env(
        "MD_REPORT_MONGODB_COLLECTION", "bill_payment_transaction_items"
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


async def _run_mysql_query(
    manager: MySqlClientManager,
    query_name: str,
    query: str,
    params: tuple[Any, ...],
) -> tuple[int, float]:
    import time as time_lib
    logger.info("Executing MySQL query: %s with params: %s", query_name, params)
    start_time = time_lib.perf_counter()
    conn = await manager.connect()
    try:
        async with conn.cursor() as cursor:
            await cursor.execute(query, params)
            row = await cursor.fetchone()
            elapsed = time_lib.perf_counter() - start_time
            if not row:
                logger.info("MySQL query %s completed in %.3fs returning no rows", query_name, elapsed)
                return 0, 0.0
            result = (int(row[0] or 0), float(row[1] or 0))
            logger.info("MySQL query %s completed in %.3fs. Result: %s", query_name, elapsed, result)
            return result
    except Exception as exc:
        logger.error("MySQL query %s failed", query_name, exc_info=exc)
        raise
    finally:
        conn.close()


async def _run_mysql_query_all(
    manager: MySqlClientManager,
    query_name: str,
    query: str,
    params: tuple[Any, ...] | None = None,
) -> list[tuple[Any, ...]]:
    import time as time_lib
    logger.info("Executing MySQL query: %s with params: %s", query_name, params)
    start_time = time_lib.perf_counter()
    conn = await manager.connect()
    try:
        async with conn.cursor() as cursor:
            await cursor.execute(query, params or ())
            rows = await cursor.fetchall()
            elapsed = time_lib.perf_counter() - start_time
            logger.info("MySQL query %s completed in %.3fs. Rows fetched: %d", query_name, elapsed, len(rows))
            return list(rows)
    except Exception as exc:
        logger.error("MySQL query %s failed", query_name, exc_info=exc)
        raise
    finally:
        conn.close()


def _execute_payment_mysql_aggregate(query_name: str, query: str, start: datetime | None, end: datetime | None) -> tuple[int, float]:
    params = (start, end) if start is not None and end is not None else ()
    return asyncio.run(_run_mysql_query(_get_payment_mysql_manager(), query_name, query, params))


def _execute_payment_mysql_query_all(
    query_name: str,
    query: str,
    params: tuple[Any, ...] | None = None,
) -> list[tuple[Any, ...]]:
    return asyncio.run(_run_mysql_query_all(_get_payment_mysql_manager(), query_name, query, params))


def _execute_postgres_aggregate(query_name: str, query: str, start: datetime | None, end: datetime | None) -> tuple[int, float]:
    import time as time_lib
    params = (start, end) if start is not None and end is not None else ()
    logger.info("Executing Postgres query: %s with params: %s", query_name, params)
    start_time = time_lib.perf_counter()
    try:
        conn = _get_postgres_connection()
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            row = cursor.fetchone()
        elapsed = time_lib.perf_counter() - start_time
        if not row:
            logger.info("Postgres query %s completed in %.3fs returning no rows", query_name, elapsed)
            return 0, 0.0
        result = (int(row[0] or 0), float(row[1] or 0))
        logger.info("Postgres query %s completed in %.3fs. Result: %s", query_name, elapsed, result)
        return result
    except Exception as exc:
        logger.error("Postgres query %s failed", query_name, exc_info=exc)
        raise


def _execute_postgres_query_single(query_name: str, query: str, params: tuple[Any, ...] | None = None) -> float:
    import time as time_lib
    logger.info("Executing Postgres query: %s with params: %s", query_name, params)
    start_time = time_lib.perf_counter()
    try:
        conn = _get_postgres_connection()
        with conn.cursor() as cursor:
            cursor.execute(query, params or ())
            row = cursor.fetchone()
        elapsed = time_lib.perf_counter() - start_time
        if not row:
            logger.info("Postgres query %s completed in %.3fs returning no rows", query_name, elapsed)
            return 0.0
        result = float(row[0] or 0)
        logger.info("Postgres query %s completed in %.3fs. Result: %s", query_name, elapsed, result)
        return result
    except Exception as exc:
        logger.error("Postgres query %s failed", query_name, exc_info=exc)
        raise


def _execute_mongo_pipeline(query_name: str, pipeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import time as time_lib
    collection = _get_mongo_collection()
    logger.info("Running Mongo pipeline: %s", query_name)
    start_time = time_lib.perf_counter()
    try:
        results = list(collection.aggregate(pipeline, allowDiskUse=True))
        elapsed = time_lib.perf_counter() - start_time
        logger.info("Mongo pipeline %s completed in %.3fs. Rows returned: %d", query_name, elapsed, len(results))
        return results
    except Exception as exc:
        logger.error("Mongo pipeline %s failed", query_name, exc_info=exc)
        raise


@activity.defn
def get_md_day_range(run_time_str: str = None) -> Dict[str, Tuple[str, str]]:
    logger.info("👉 get_md_day_range activity started with input run_time_str: %s", run_time_str)
    try:
        tz_name = _env("MD_REPORT_TIMEZONE", "Africa/Lagos")
        logger.info("Using timezone configuration: %s", tz_name)
        
        try:
            tz = ZoneInfo(tz_name)
            if run_time_str:
                dt = datetime.fromisoformat(run_time_str.replace("Z", "+00:00"))
                now = dt.astimezone(tz)
            else:
                now = datetime.now(tz)
        except ZoneInfoNotFoundError as e:
            logger.warning(
                "Time zone not found; falling back to local time",
                extra={"tz": tz_name},
                exc_info=e
            )
            tz = None
            if run_time_str:
                dt = datetime.fromisoformat(run_time_str.replace("Z", "+00:00"))
                now = dt.astimezone()
            else:
                now = datetime.now().astimezone()
                
        today = now.date()
        yesterday = today - timedelta(days=1)
        if tz is None:
            start_dt = datetime.combine(yesterday, time.min).astimezone()
            end_dt = datetime.combine(today, time.min).astimezone()
        else:
            start_dt = datetime.combine(yesterday, time.min, tzinfo=tz)
            end_dt = datetime.combine(today, time.min, tzinfo=tz)
            
        logger.info(
            "Computed MD day range successfully: start=%s, end=%s, tz=%s",
            start_dt.isoformat(),
            end_dt.isoformat(),
            str(tz or now.tzinfo)
        )
        return {
            "day": (
                start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                end_dt.strftime("%Y-%m-%d %H:%M:%S"),
            )
        }
    except Exception as exc:
        logger.error("❌ get_md_day_range activity failed with an uncaught exception", exc_info=exc)
        raise


def _execute_payment_mysql_smart(query_name: str, query: str, params: tuple[Any, ...]) -> Any:
    if "GROUP BY" in query.upper():
        return _execute_payment_mysql_query_all(query_name, query, params)
    start = params[0] if len(params) > 0 else None
    end = params[1] if len(params) > 1 else None
    return _execute_payment_mysql_aggregate(query_name, query, start, end)


@activity.defn
def build_md_daily_metrics(
    date_range: Dict[str, Tuple[str, str]]
) -> Dict[str, Any]:
    start_raw, end_raw = date_range["day"]
    logger.info(
        "Building MD daily metrics",
        extra={"start": start_raw, "end": end_raw},
    )
    start = datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S")
    end = datetime.strptime(end_raw, "%Y-%m-%d %H:%M:%S")

    metrics = MDMetrics(
        mongo_executor=_execute_mongo_pipeline,
        mysql_executor=_execute_payment_mysql_smart,
        postgres_executor=lambda name, q, p: _execute_postgres_aggregate(name, q, p[0], p[1]) if len(p) >= 2 else _execute_postgres_query_single(name, q, ()),
    )

    results = metrics.get_daily_metrics(start, end)

    logger.info("MD daily metrics built", extra={"metrics": list(results.keys())})
    return {
        "metrics": results,
        "date_range": date_range,
    }


@activity.defn
def send_md_slack_report(
    metrics_data: Dict[str, Any],
) -> bool:
    try:
        metrics = metrics_data.get("metrics", {})
        date_range = metrics_data.get("date_range", {})

        logger.info("Formatting MD report for Slack")
        slack_message = SlackFormatter.format_md_report(metrics, date_range)

        slack_webhook_url = _env("MD_SLACK_WEBHOOK_URL")
        if not slack_webhook_url:
            logger.error("SLACK_WEBHOOK_URL not configured")
            return False

        notification_service = NotificationService.from_env()
        slack_sent = notification_service.send_slack_webhook(slack_webhook_url, slack_message)
        if slack_sent:
            logger.info("MD report sent to Slack successfully")
            return True
        else:
            logger.error("Failed to send MD report to Slack via NotificationService")
            return False

    except Exception as exc:
        logger.error("Failed to send MD slack report: %s", exc, exc_info=True)
        return False
