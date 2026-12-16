import asyncio
import json
import logging
import os
import smtplib
import traceback
from datetime import datetime, time, timedelta
from email.message import EmailMessage
from typing import Any, Dict, List, Tuple

import asyncpg
from motor.motor_asyncio import AsyncIOMotorClient
from temporalio import activity

from common.weekly_report_queries import get_mongo_pipeline, get_postgres_queries

logger = logging.getLogger(__name__)

# Global client for reuse
mongodb_client = None
postgres_pool = None


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


async def setup_mongodb():
    """Initialize MongoDB connection."""
    global mongodb_client
    mongodb_uri = _env("WEEKLY_REPORT_MONGODB_URI") or _env("MONGO_URI")
    mongodb_database = _env("WEEKLY_REPORT_MONGODB_DATABASE") or _env("MONGO_DB")
    if not mongodb_uri or not mongodb_database:
        raise ValueError(
            "Missing Mongo configuration. Set WEEKLY_REPORT_MONGODB_URI/WEEKLY_REPORT_MONGODB_DATABASE "
            "or fallback MONGO_URI/MONGO_DB."
        )
    if not mongodb_client:
        mongodb_client = AsyncIOMotorClient(mongodb_uri)
    return mongodb_client[mongodb_database]


async def setup_postgres() -> asyncpg.Pool:
    """Initialize PostgreSQL connection pool."""
    global postgres_pool
    postgres_dsn = _env("WEEKLY_REPORT_POSTGRES_DSN")
    postgres_host = _env("WEEKLY_REPORT_POSTGRES_HOST")
    postgres_database = _env("WEEKLY_REPORT_POSTGRES_DATABASE")
    postgres_username = _env("WEEKLY_REPORT_POSTGRES_USERNAME")
    postgres_password = _env("WEEKLY_REPORT_POSTGRES_PASSWORD")
    postgres_port = int(_env("WEEKLY_REPORT_POSTGRES_PORT", "5432"))
    if not postgres_dsn:
        missing = []
        if not postgres_host:
            missing.append("POSTGRES_HOST")
        if not postgres_database:
            missing.append("POSTGRES_DATABASE")
        if not postgres_username:
            missing.append("POSTGRES_USERNAME")
        if not postgres_password:
            missing.append("POSTGRES_PASSWORD")

        if missing:
            raise ValueError(
                "Provide WEEKLY_REPORT_POSTGRES_DSN or configure missing values: "
                + ", ".join(missing)
            )

    if not postgres_pool:
        if postgres_dsn:
            postgres_pool = await asyncpg.create_pool(
                dsn=postgres_dsn, min_size=1, max_size=5
            )
        else:
            postgres_pool = await asyncpg.create_pool(
                host=postgres_host,
                port=postgres_port,
                database=postgres_database,
                user=postgres_username,
                password=postgres_password,
                min_size=1,
                max_size=5,
            )
    return postgres_pool


async def _execute_postgres_aggregate(query: str, start: str, end: str) -> Dict[str, Any]:
    """Execute one aggregate query and normalize response shape."""
    start_dt = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
    end_dt = datetime.strptime(end, "%Y-%m-%d %H:%M:%S")

    pool = await setup_postgres()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(query, start_dt, end_dt)

    if not row:
        return {"count": 0, "total": 0}

    return {
        "count": int(row.get("count") or 0),
        "total": float(row.get("total") or 0),
    }


@activity.defn
async def execute_postgres_queries(date_range: Dict[str, Tuple[str, str]]) -> Dict[str, Any]:
    """Execute PostgreSQL queries for both recent and previous weeks."""
    try:
        recent_start, recent_end = date_range["recent_week"]
        previous_start, previous_end = date_range["previous_week"]
        postgres_queries = get_postgres_queries()

        results = {
            "recent_week": {
                "bank_transfers": await _execute_postgres_aggregate(
                    postgres_queries["bank_transfers"], recent_start, recent_end
                ),
                "wallet_funding": await _execute_postgres_aggregate(
                    postgres_queries["wallet_funding"], recent_start, recent_end
                ),
                "reversals": await _execute_postgres_aggregate(
                    postgres_queries["reversals"], recent_start, recent_end
                ),
            },
            "previous_week": {
                "bank_transfers": await _execute_postgres_aggregate(
                    postgres_queries["bank_transfers"], previous_start, previous_end
                ),
                "wallet_funding": await _execute_postgres_aggregate(
                    postgres_queries["wallet_funding"], previous_start, previous_end
                ),
                "reversals": await _execute_postgres_aggregate(
                    postgres_queries["reversals"], previous_start, previous_end
                ),
            },
        }

        logger.info("PostgreSQL queries executed successfully")
        return results
    except Exception as e:
        logger.error(f"PostgreSQL queries failed: {str(e)}\n{traceback.format_exc()}")
        raise


@activity.defn
async def execute_mongodb_queries(date_range: Dict[str, Tuple[str, str]]) -> Dict[str, Any]:
    """Execute MongoDB queries for both recent and previous weeks."""
    try:
        db = await setup_mongodb()
        collection_name = _env("WEEKLY_REPORT_MONGODB_COLLECTION", "bill_payment_transaction_items")
        collection = db[collection_name]

        recent_start, recent_end = date_range["recent_week"]
        previous_start, previous_end = date_range["previous_week"]

        results: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
            "recent_week": {},
            "previous_week": {},
        }

        async def _run_aggregation(
            pipeline: List[Dict[str, Any]], label: str
        ) -> List[Dict[str, Any]]:
            start_ts = datetime.now()
            rows = await collection.aggregate(
                pipeline,
                allowDiskUse=True,
                maxTimeMS=900_000,  # 15 minutes server-side ceiling per pipeline
            ).to_list(None)
            duration = (datetime.now() - start_ts).total_seconds()
            logger.info(f"Mongo aggregation '{label}' completed in {duration:.2f}s")
            return rows

        recent_pipeline = get_mongo_pipeline("service_summary", recent_start, recent_end)
        results["recent_week"]["service_summary"] = await _run_aggregation(
            recent_pipeline, "recent_service_summary"
        )

        previous_pipeline = get_mongo_pipeline("service_summary", previous_start, previous_end)
        results["previous_week"]["service_summary"] = await _run_aggregation(
            previous_pipeline, "previous_service_summary"
        )

        recent_util_pipeline = get_mongo_pipeline("util_summary", recent_start, recent_end)
        results["recent_week"]["util_summary"] = await _run_aggregation(
            recent_util_pipeline, "recent_util_summary"
        )

        previous_util_pipeline = get_mongo_pipeline("util_summary", previous_start, previous_end)
        results["previous_week"]["util_summary"] = await _run_aggregation(
            previous_util_pipeline, "previous_util_summary"
        )

        recent_merchant_pipeline = get_mongo_pipeline("top_merchants", recent_start, recent_end)
        results["recent_week"]["top_merchants"] = await _run_aggregation(
            recent_merchant_pipeline, "recent_top_merchants"
        )

        previous_merchant_pipeline = get_mongo_pipeline(
            "top_merchants", previous_start, previous_end
        )
        results["previous_week"]["top_merchants"] = await _run_aggregation(
            previous_merchant_pipeline, "previous_top_merchants"
        )

        recent_daily_tx_pipeline = get_mongo_pipeline(
            "daily_transaction_summary", recent_start, recent_end
        )
        results["recent_week"]["daily_transaction_summary"] = await _run_aggregation(
            recent_daily_tx_pipeline, "recent_daily_transaction_summary"
        )

        previous_daily_tx_pipeline = get_mongo_pipeline(
            "daily_transaction_summary", previous_start, previous_end
        )
        results["previous_week"]["daily_transaction_summary"] = await _run_aggregation(
            previous_daily_tx_pipeline, "previous_daily_transaction_summary"
        )

        logger.info("MongoDB dual-week queries executed successfully")
        return results
    except Exception as e:
        logger.error(f"MongoDB dual-week queries failed: {str(e)}\n{traceback.format_exc()}")
        raise


def calculate_trend(recent: float, previous: float) -> str:
    """Calculate trend between recent and previous values."""
    if recent > previous:
        return "increased"
    if recent < previous:
        return "decreased"
    return "same"


def _normalize_summary_item(
    item: Dict[str, Any], label_key: str
) -> Dict[str, Any]:
    """Normalize aggregate summary items into consistent numeric output."""
    return {
        label_key: item.get(label_key, "N/A"),
        "totalAmount": float(item.get("totalAmount", 0) or 0),
        "totalCommission": float(item.get("totalCommission", 0) or 0),
        "count": int(item.get("count", 0) or 0),
    }


def _normalize_daily_tx_item(item: Dict[str, Any]) -> Dict[str, Any]:
    day_str = item.get("day", "")
    day_name = "Unknown"
    if isinstance(day_str, str) and day_str:
        try:
            day_name = datetime.strptime(day_str, "%Y-%m-%d").strftime("%A")
        except ValueError:
            day_name = day_str

    total_transactions = int(item.get("total_transactions", 0) or 0)
    total_fulfilled = int(item.get("total_fulfilled", 0) or 0)
    total_failed = int(item.get("total_failed", 0) or 0)
    fulfilled_percentage = (
        (total_fulfilled / total_transactions) * 100 if total_transactions > 0 else 0.0
    )

    return {
        "day": day_str,
        "day_name": day_name,
        "total_transactions": total_transactions,
        "total_fulfilled": total_fulfilled,
        "total_failed": total_failed,
        "fulfilled_percentage": round(fulfilled_percentage, 2),
    }


@activity.defn
async def calculate_business_parameters(
    postgres_results: Dict[str, Any], mongo_results: Dict[str, Any]
) -> Dict[str, Any]:
    """Calculate business parameters from PostgreSQL and MongoDB outputs."""
    try:
        parameters: Dict[str, Any] = {}

        recent_funding = postgres_results["recent_week"]["wallet_funding"]
        previous_funding = postgres_results["previous_week"]["wallet_funding"]
        recent_funding_total = float(recent_funding.get("total", 0) or 0)
        previous_funding_total = float(previous_funding.get("total", 0) or 0)

        parameters["TOTAL_FUNDING"] = {
            "recent": recent_funding_total,
            "previous": previous_funding_total,
            "trend": calculate_trend(recent_funding_total, previous_funding_total),
        }

        recent_reversals = postgres_results["recent_week"]["reversals"]
        previous_reversals = postgres_results["previous_week"]["reversals"]
        recent_reversals_total = float(recent_reversals.get("total", 0) or 0)
        previous_reversals_total = float(previous_reversals.get("total", 0) or 0)

        parameters["TOTAL_REVERSALS"] = {
            "recent": recent_reversals_total,
            "previous": previous_reversals_total,
            "trend": calculate_trend(recent_reversals_total, previous_reversals_total),
        }

        recent_services = mongo_results["recent_week"].get("service_summary", [])
        previous_services = mongo_results["previous_week"].get("service_summary", [])

        recent_revenue = sum(float(service.get("totalAmount", 0) or 0) for service in recent_services)
        previous_revenue = sum(
            float(service.get("totalAmount", 0) or 0) for service in previous_services
        )

        parameters["TOTAL_TRANSACTION_AMOUNT"] = {
            "recent": recent_revenue,
            "previous": previous_revenue,
            "trend": calculate_trend(recent_revenue, previous_revenue),
        }

        recent_volume = sum(int(service.get("count", 0) or 0) for service in recent_services)
        previous_volume = sum(int(service.get("count", 0) or 0) for service in previous_services)

        parameters["TOTAL_TRANSACTION_COUNT"] = {
            "recent": recent_volume,
            "previous": previous_volume,
            "trend": calculate_trend(float(recent_volume), float(previous_volume)),
        }

        recent_commission = sum(
            float(service.get("totalCommission", 0) or 0) for service in recent_services
        )
        previous_commission = sum(
            float(service.get("totalCommission", 0) or 0) for service in previous_services
        )

        parameters["TOTAL_COMMISSIONS_EARNED"] = {
            "recent": recent_commission,
            "previous": previous_commission,
            "trend": calculate_trend(recent_commission, previous_commission),
        }

        recent_avg = (recent_revenue / recent_volume) if recent_volume > 0 else 0.0
        previous_avg = (previous_revenue / previous_volume) if previous_volume > 0 else 0.0

        parameters["AVG_VAL"] = {
            "recent": recent_avg,
            "previous": previous_avg,
            "trend": calculate_trend(recent_avg, previous_avg),
        }

        parameters["TOP_SERVICE"] = {
            "recent": [
                _normalize_summary_item(item, "service")
                for item in sorted(
                    recent_services,
                    key=lambda s: float(s.get("totalAmount", 0) or 0),
                    reverse=True,
                )
            ],
            "previous": [
                _normalize_summary_item(item, "service")
                for item in sorted(
                    previous_services,
                    key=lambda s: float(s.get("totalAmount", 0) or 0),
                    reverse=True,
                )
            ],
        }

        recent_utils = mongo_results["recent_week"].get("util_summary", [])
        previous_utils = mongo_results["previous_week"].get("util_summary", [])
        parameters["TOP_UTILS"] = {
            "recent": [
                _normalize_summary_item(item, "util")
                for item in sorted(
                    recent_utils,
                    key=lambda u: float(u.get("totalAmount", 0) or 0),
                    reverse=True,
                )[:5]
            ],
            "previous": [
                _normalize_summary_item(item, "util")
                for item in sorted(
                    previous_utils,
                    key=lambda u: float(u.get("totalAmount", 0) or 0),
                    reverse=True,
                )[:5]
            ],
        }

        recent_merchants = mongo_results["recent_week"].get("top_merchants", [])
        previous_merchants = mongo_results["previous_week"].get("top_merchants", [])
        parameters["TOP_MERCHANTS"] = {
            "recent": [
                {
                    "merchant_id": item.get("merchant_id"),
                    "business_name": item.get("business_name", "N/A"),
                    "totalAmount": float(item.get("totalAmount", 0) or 0),
                    "totalCommission": float(item.get("totalCommission", 0) or 0),
                    "count": int(item.get("count", 0) or 0),
                }
                for item in sorted(
                    recent_merchants,
                    key=lambda m: float(m.get("totalCommission", 0) or 0),
                    reverse=True,
                )[:5]
            ],
            "previous": [
                {
                    "merchant_id": item.get("merchant_id"),
                    "business_name": item.get("business_name", "N/A"),
                    "totalAmount": float(item.get("totalAmount", 0) or 0),
                    "totalCommission": float(item.get("totalCommission", 0) or 0),
                    "count": int(item.get("count", 0) or 0),
                }
                for item in sorted(
                    previous_merchants,
                    key=lambda m: float(m.get("totalCommission", 0) or 0),
                    reverse=True,
                )[:5]
            ],
        }

        recent_daily = mongo_results["recent_week"].get("daily_transaction_summary", [])
        previous_daily = mongo_results["previous_week"].get("daily_transaction_summary", [])

        normalized_recent_daily = sorted(
            [_normalize_daily_tx_item(item) for item in recent_daily],
            key=lambda d: d["total_transactions"],
            reverse=True,
        )
        normalized_previous_daily = sorted(
            [_normalize_daily_tx_item(item) for item in previous_daily],
            key=lambda d: d["total_transactions"],
            reverse=True,
        )

        parameters["DAILY_TX_RANKING"] = {
            "recent": normalized_recent_daily,
            "previous": normalized_previous_daily,
        }

        parameters["WEEKLY_TX_TOTALS"] = {
            "total_transactions": {
                "recent": sum(item["total_transactions"] for item in normalized_recent_daily),
                "previous": sum(item["total_transactions"] for item in normalized_previous_daily),
                "trend": calculate_trend(
                    float(sum(item["total_transactions"] for item in normalized_recent_daily)),
                    float(sum(item["total_transactions"] for item in normalized_previous_daily)),
                ),
            },
            "total_fulfilled": {
                "recent": sum(item["total_fulfilled"] for item in normalized_recent_daily),
                "previous": sum(item["total_fulfilled"] for item in normalized_previous_daily),
                "trend": calculate_trend(
                    float(sum(item["total_fulfilled"] for item in normalized_recent_daily)),
                    float(sum(item["total_fulfilled"] for item in normalized_previous_daily)),
                ),
            },
            "total_failed": {
                "recent": sum(item["total_failed"] for item in normalized_recent_daily),
                "previous": sum(item["total_failed"] for item in normalized_previous_daily),
                "trend": calculate_trend(
                    float(sum(item["total_failed"] for item in normalized_recent_daily)),
                    float(sum(item["total_failed"] for item in normalized_previous_daily)),
                ),
            },
        }

        logger.info("Business parameters calculated successfully")
        return parameters
    except Exception as e:
        logger.error(f"Failed to calculate business parameters: {str(e)}\n{traceback.format_exc()}")
        raise


@activity.defn
async def get_date_range() -> Dict[str, Tuple[str, str]]:
    """Calculate recent/previous week windows in YYYY-MM-DD HH:MM:SS format."""
    today = datetime.now().date()

    recent_start_dt = datetime.combine(today - timedelta(days=7), time.min)
    recent_end_dt = datetime.combine(today, time.min)

    previous_start_dt = datetime.combine(today - timedelta(days=14), time.min)
    previous_end_dt = datetime.combine(today - timedelta(days=7), time.min)

    return {
        "recent_week": (
            recent_start_dt.strftime("%Y-%m-%d %H:%M:%S"),
            recent_end_dt.strftime("%Y-%m-%d %H:%M:%S"),
        ),
        "previous_week": (
            previous_start_dt.strftime("%Y-%m-%d %H:%M:%S"),
            previous_end_dt.strftime("%Y-%m-%d %H:%M:%S"),
        ),
    }


@activity.defn
async def send_to_zoho_mail(query_result: Dict[str, Any]) -> bool:
    """Send query results by Zoho Mail using SMTP."""
    try:
        zoho_email = _env("WEEKLY_REPORT_ZOHO_EMAIL")
        zoho_app_password = _env("WEEKLY_REPORT_ZOHO_APP_PASSWORD")
        zoho_to_emails = _env("WEEKLY_REPORT_ZOHO_TO_EMAILS")
        if not zoho_email or not zoho_app_password:
            logger.error(
                "Missing Zoho credentials: WEEKLY_REPORT_ZOHO_EMAIL or WEEKLY_REPORT_ZOHO_APP_PASSWORD"
            )
            return False

        to_emails = [email.strip() for email in zoho_to_emails.split(",") if email.strip()]
        if not to_emails:
            logger.error("No recipients configured in WEEKLY_REPORT_ZOHO_TO_EMAILS")
            return False

        subject, body, attachments = _format_email_message(query_result)
        await asyncio.to_thread(
            _send_email_sync,
            subject,
            body,
            to_emails,
            zoho_email,
            zoho_app_password,
            attachments,
        )
        local_presentation_path = query_result.get("local_presentation_path")
        if isinstance(local_presentation_path, str) and local_presentation_path.strip():
            try:
                if os.path.exists(local_presentation_path):
                    os.remove(local_presentation_path)
                    logger.info("Deleted local weekly report file: %s", local_presentation_path)
            except Exception as cleanup_err:
                logger.warning(
                    "Email sent but failed to delete local weekly report file '%s': %s",
                    local_presentation_path,
                    cleanup_err,
                )
        return True
    except Exception as e:
        logger.error(f"Failed to send Zoho Mail: {str(e)}\n{traceback.format_exc()}")
        return False


def _format_email_message(
    query_result: Dict[str, Any],
) -> tuple[str, str, List[Tuple[str, bytes, str]]]:
    """Format query results for email and optional attachments."""
    query_name = query_result.get("query_name", "unnamed")
    timestamp = query_result.get("timestamp", "")
    friendly_timestamp = timestamp
    try:
        friendly_timestamp = datetime.fromisoformat(timestamp).strftime("%d %b %Y")
    except Exception:
        pass

    if query_result.get("success"):
        count = query_result.get("count", 0)
        subject = f"Accelerate Platform Weekly Summary - {friendly_timestamp}"
        data = query_result.get("data", [])

        if _is_business_kpi_payload(data):
            attachments: List[Tuple[str, bytes, str]] = []
            presentation_path = query_result.get("presentation_path")
            local_presentation_path = query_result.get("local_presentation_path")
            attachment_path = (
                local_presentation_path
                if isinstance(local_presentation_path, str) and local_presentation_path.strip()
                else None
            )
            if attachment_path:
                file_attachment = _attachment_from_file_path(attachment_path)
                if file_attachment is not None:
                    attachments.append(file_attachment)

            body = "\n".join(
                [
                    "Kindly find the weekly summary link below.",
                    "",
                    f"Query: {query_name}",
                    "Status: Success",
                    f"Timestamp: {friendly_timestamp}",
                ]
            )
            return subject, body, attachments

        lines = [
            "Kindly find attached weekly summary of the accelerate platform.",
            "",
            f"Query: {query_name}",
            "Status: Success",
            f"Records: {count}",
            f"Timestamp: {friendly_timestamp}",
            "",
        ]
        sample_data = data[:3]
        if sample_data:
            lines.append("Sample Records:")
            lines.append(json.dumps(sample_data, indent=2, default=str))
            if count > 3:
                lines.append(f"... and {count - 3} more records")
        return subject, "\n".join(lines), []

    subject = f"[Query Failed] {query_name}"
    body = "\n".join(
        [
            f"Query: {query_name}",
            "Status: Failed",
            f"Timestamp: {timestamp}",
            "",
            f"Error: {query_result.get('error', 'Unknown error')}",
        ]
    )
    return subject, body, []


def _attachment_from_file_path(file_path: str) -> Tuple[str, bytes, str] | None:
    try:
        with open(file_path, "rb") as f:
            content_bytes = f.read()
        filename = file_path.split("\\")[-1].split("/")[-1]
        content_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        return filename, content_bytes, content_type
    except Exception as e:
        logger.error(f"Failed to load attachment from path '{file_path}': {e}")
        return None


def _is_business_kpi_payload(data: Any) -> bool:
    if not isinstance(data, list) or not data:
        return False
    first = data[0]
    return isinstance(first, dict) and "TOTAL_FUNDING" in first


def _send_email_sync(
    subject: str,
    body: str,
    to_emails: list[str],
    zoho_email: str,
    zoho_app_password: str,
    attachments: List[Tuple[str, bytes, str]] | None = None,
) -> None:
    """Blocking SMTP send (run via asyncio.to_thread)."""
    msg = EmailMessage()
    msg["From"] = zoho_email
    msg["To"] = ", ".join(to_emails)
    msg["Subject"] = subject
    msg.set_content(body)
    for attachment in attachments or []:
        filename, content_bytes, content_type = attachment
        maintype, subtype = content_type.split("/", 1)
        msg.add_attachment(
            content_bytes,
            maintype=maintype,
            subtype=subtype,
            filename=filename,
        )

    smtp_host = _env("WEEKLY_REPORT_ZOHO_SMTP_HOST", "smtp.zoho.com")
    smtp_port = int(_env("WEEKLY_REPORT_ZOHO_SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30) as smtp:
        smtp.login(zoho_email, zoho_app_password)
        smtp.send_message(msg)
