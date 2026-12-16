from __future__ import annotations

import logging
import os
import traceback
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from temporalio import activity

from clients.mongo_client import MongoClientManager
from services.notification_service import NotificationService
from services.storage_service import StorageService
from services.slide_creator import (
    SlideCreator,
    HeaderData,
    TableDataData,
    ChartDataData,
    CoverKpiCardData,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Singleton client manager
# ---------------------------------------------------------------------------
_mongo_manager: MongoClientManager | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _progress(message: str) -> None:
    logger.info(message)
    print(message, flush=True)


def _get_collection(collection_name: str):
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env()
    return _mongo_manager.get_database()[collection_name]


def _tx_collection():
    return _get_collection(
        _env("CS_ANALYTICS_TX_COLLECTION", "bill_payment_transaction_items")
    )


def _kyc_collection():
    return _get_collection(
        _env("CS_ANALYTICS_KYC_COLLECTION", "merchant_kyc_items")
    )


def _migration_collection():
    return _get_collection(
        _env("CS_ANALYTICS_MIGRATION_COLLECTION", "merchant_migration_items")
    )


def _run_pipeline(collection, pipeline: List[Dict]) -> List[Dict]:
    return list(collection.aggregate(pipeline, allowDiskUse=True))


def _fmt_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def _fmt_pct(value: Any) -> str:
    try:
        return f"{float(str(value).replace('%', '').strip()):.2f}%"
    except (TypeError, ValueError):
        return "0.00%"


def _fmt_period(start_raw: str, end_raw: str) -> str:
    try:
        s = datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S")
        e = datetime.strptime(end_raw, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return f"{start_raw} – {end_raw}"
    if s.year == e.year:
        return f"Week of {s.strftime('%b %d')}–{e.strftime('%b %d, %Y')}"
    return f"Week of {s.strftime('%b %d, %Y')}–{e.strftime('%b %d, %Y')}"


def _table_dict(headers: List[str], rows: List[List[str]]) -> Dict[str, Any]:
    return {"headers": headers, "rows": rows}


def _get_recipients() -> List[str]:
    raw = (
        _env("CS_ANALYTICS_TO_EMAILS")
        or _env("ACCOUNT_REPORT_TO_EMAILS")
        or _env("WEEKLY_REPORT_ZOHO_TO_EMAILS")
    )
    return [e.strip() for e in raw.split(",") if e.strip()]


def _attachment_from_path(file_path: str) -> Tuple[str, bytes, str] | None:
    try:
        with open(file_path, "rb") as fh:
            content = fh.read()
        filename = Path(file_path).name
        content_type = (
            "application/vnd.openxmlformats-officedocument"
            ".presentationml.presentation"
        )
        return filename, content, content_type
    except Exception as exc:
        logger.error("Could not load attachment '%s': %s", file_path, exc)
        return None


# ---------------------------------------------------------------------------
# MongoDB aggregation queries  (one per PDF section)
# ---------------------------------------------------------------------------

def _query_unsuccessful_transactions(
    start: datetime, end: datetime
) -> List[Dict[str, Any]]:
    """
    Per-merchant failed transaction stats ranked by failure rate (PDF page 2).
    Columns: Merchant | Total Transactions | Failed Transactions |
             Failure Rate % | Successful Transactions | Manual Resync Count
    """
    pipeline = [
        {"$match": {"createdAt": {"$gte": start, "$lt": end}}},
        {
            "$group": {
                "_id": "$merchant_name",
                "total_transactions": {"$sum": 1},
                "failed_transactions": {
                    "$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}
                },
                "successful_transactions": {
                    "$sum": {"$cond": [{"$eq": ["$status", "fulfilled"]}, 1, 0]}
                },
                "manual_resync_count": {
                    "$sum": {"$cond": [{"$eq": ["$manual_resync", True]}, 1, 0]}
                },
            }
        },
        {
            "$addFields": {
                "failure_rate_pct": {
                    "$cond": [
                        {"$gt": ["$total_transactions", 0]},
                        {
                            "$multiply": [
                                {
                                    "$divide": [
                                        "$failed_transactions",
                                        "$total_transactions",
                                    ]
                                },
                                100,
                            ]
                        },
                        0,
                    ]
                }
            }
        },
        {"$match": {"failed_transactions": {"$gt": 0}}},
        {"$sort": {"failure_rate_pct": -1}},
        {"$limit": 20},
    ]
    return _run_pipeline(_tx_collection(), pipeline)


def _query_outstanding_kyc(
    start: datetime, end: datetime
) -> List[Dict[str, Any]]:
    """
    Merchants with pending / in-review KYC, ordered by days outstanding (PDF page 3).
    Columns: Merchant | KYC Status | KYC Level | Missing/Issue |
             Days Outstanding | Last Activity Date
    """
    pipeline = [
        {
            "$match": {
                "kyc_status": {"$in": ["Pending", "In review"]},
                "updatedAt": {"$lt": end},
            }
        },
        {
            "$project": {
                "merchant_name": 1,
                "kyc_status": 1,
                "kyc_level": 1,
                "missing_issue": 1,
                "days_outstanding": {
                    "$dateDiff": {
                        "startDate": "$updatedAt",
                        "endDate": end,
                        "unit": "day",
                    }
                },
                "last_activity_date": {
                    "$dateToString": {
                        "format": "%d/%m/%Y",
                        "date": "$updatedAt",
                    }
                },
            }
        },
        {"$sort": {"days_outstanding": -1}},
        {"$limit": 20},
    ]
    return _run_pipeline(_kyc_collection(), pipeline)


def _query_migrated_merchants(
    start: datetime, end: datetime
) -> List[Dict[str, Any]]:
    """
    Merchants in the migration pipeline with current status (PDF page 4).
    Columns: Merchant | Migration Date | Migration Status |
             Support Status | Issue Type | Open Issues
    """
    pipeline = [
        {"$match": {"migration_date": {"$gte": start, "$lt": end}}},
        {
            "$project": {
                "merchant_name": 1,
                "migration_date": {
                    "$dateToString": {"format": "%d/%m/%Y", "date": "$migration_date"}
                },
                "migration_status": 1,
                "support_status": 1,
                "issue_type": 1,
                "open_issues": 1,
            }
        },
        {"$sort": {"open_issues": -1}},
        {"$limit": 20},
    ]
    return _run_pipeline(_migration_collection(), pipeline)


def _query_daily_migration_counts(
    recent_start: datetime,
    recent_end: datetime,
    previous_start: datetime,
    previous_end: datetime,
) -> Dict[str, Any]:
    """
    Daily migrated merchant counts for this week vs last week (PDF page 5 chart).
    Categories: Mon Tue Wed Thur Fri Sat Sun
    """
    # MongoDB $dayOfWeek: 1=Sun, 2=Mon … 7=Sat
    DOW_MAP = {2: "Mon", 3: "Tue", 4: "Wed", 5: "Thur", 6: "Fri", 7: "Sat", 1: "Sun"}
    ORDERED = ["Mon", "Tue", "Wed", "Thur", "Fri", "Sat", "Sun"]

    def _daily_pipeline(w_start: datetime, w_end: datetime) -> List[Dict]:
        return [
            {"$match": {"migration_date": {"$gte": w_start, "$lt": w_end}}},
            {
                "$group": {
                    "_id": {"$dayOfWeek": "$migration_date"},
                    "count": {"$sum": 1},
                }
            },
            {"$sort": {"_id": 1}},
        ]

    def _to_map(rows: List[Dict]) -> Dict[str, int]:
        return {DOW_MAP.get(r["_id"], "?"): int(r.get("count", 0)) for r in rows}

    coll = _migration_collection()
    this_map = _to_map(_run_pipeline(coll, _daily_pipeline(recent_start, recent_end)))
    last_map = _to_map(_run_pipeline(coll, _daily_pipeline(previous_start, previous_end)))

    return {
        "categories": ORDERED,
        "series": [
            {"name": "This week", "values": [this_map.get(d, 0) for d in ORDERED]},
            {"name": "Last week", "values": [last_map.get(d, 0) for d in ORDERED]},
        ],
    }


def _query_transfer_summary(
    start: datetime, end: datetime
) -> Dict[str, Any]:
    """
    Aggregate transfer transaction metrics for the window (PDF page 6).
    Metrics: Total Transfers | Successful | Failed | Pending | Success Rate |
             Failure Rate | Pending Rate | Avg Processing Time | Pending > 24 hrs
    """
    pipeline = [
        {
            "$match": {
                "service": "transfer",
                "createdAt": {"$gte": start, "$lt": end},
            }
        },
        {
            "$group": {
                "_id": None,
                "total_transfers": {"$sum": 1},
                "successful": {
                    "$sum": {"$cond": [{"$eq": ["$status", "fulfilled"]}, 1, 0]}
                },
                "failed": {
                    "$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}
                },
                "pending": {
                    "$sum": {"$cond": [{"$eq": ["$status", "pending"]}, 1, 0]}
                },
                "avg_processing_secs": {"$avg": "$processing_time_seconds"},
                "pending_gt_24hrs": {
                    "$sum": {
                        "$cond": [
                            {
                                "$and": [
                                    {"$eq": ["$status", "pending"]},
                                    {"$gt": ["$processing_time_seconds", 86400]},
                                ]
                            },
                            1,
                            0,
                        ]
                    }
                },
            }
        },
    ]
    rows = _run_pipeline(_tx_collection(), pipeline)
    if not rows:
        return {
            "total_transfers": 0,
            "successful": 0,
            "failed": 0,
            "pending": 0,
            "success_rate": 0.0,
            "failure_rate": 0.0,
            "pending_rate": 0.0,
            "avg_processing_time": "N/A",
            "pending_gt_24hrs": 0,
        }
    row = rows[0]
    total = int(row.get("total_transfers") or 0) or 1  # guard division by zero
    successful = int(row.get("successful") or 0)
    failed = int(row.get("failed") or 0)
    pending = int(row.get("pending") or 0)
    avg_secs = float(row.get("avg_processing_secs") or 0)
    avg_mins = avg_secs / 60 if avg_secs else 0
    return {
        "total_transfers": total,
        "successful": successful,
        "failed": failed,
        "pending": pending,
        "success_rate": round((successful / total) * 100, 1),
        "failure_rate": round((failed / total) * 100, 1),
        "pending_rate": round((pending / total) * 100, 1),
        "avg_processing_time": f"{avg_mins:.1f} mins",
        "pending_gt_24hrs": int(row.get("pending_gt_24hrs") or 0),
    }


# ---------------------------------------------------------------------------
# Activities
# ---------------------------------------------------------------------------

@activity.defn(name="get_customer_service_week_range")
def get_customer_service_week_range() -> Dict[str, Tuple[str, str]]:
    """
    Compute the current (recent) and previous week date ranges in Lagos time.
    Returns {"recent_week": (start, end), "previous_week": (start, end)}.
    """
    tz_name = _env("WEEKLY_REPORT_TIMEZONE", "Africa/Lagos")
    try:
        tz = ZoneInfo(tz_name)
        now = datetime.now(tz)
    except ZoneInfoNotFoundError:
        logger.warning("Timezone '%s' not found; falling back to local time", tz_name)
        now = datetime.now().astimezone()
        tz = now.tzinfo

    today = now.date()
    recent_end = datetime.combine(today, time.min, tzinfo=tz)
    recent_start = recent_end - timedelta(days=7)
    previous_end = recent_start
    previous_start = previous_end - timedelta(days=7)

    result: Dict[str, Tuple[str, str]] = {
        "recent_week": (
            recent_start.strftime("%Y-%m-%d %H:%M:%S"),
            recent_end.strftime("%Y-%m-%d %H:%M:%S"),
        ),
        "previous_week": (
            previous_start.strftime("%Y-%m-%d %H:%M:%S"),
            previous_end.strftime("%Y-%m-%d %H:%M:%S"),
        ),
    }
    logger.info(
        "Customer service week range computed",
        extra={"recent_week": result["recent_week"], "previous_week": result["previous_week"]},
    )
    return result


@activity.defn(name="build_customer_service_data")
def build_customer_service_data(
    date_range: Dict[str, Tuple[str, str]],
) -> Dict[str, Any]:
    """
    Query all five customer service report sections from MongoDB.

    Sections:
      1. Unsuccessful Transactions  (per-merchant failure stats)
      2. Outstanding KYC            (pending / in-review KYC cases)
      3. Migrated Merchants         (migration + support status)
      4. Daily Migration Count      (this week vs last week, Mon–Sun)
      5. Transfer Transactions Summary (aggregate transfer metrics)
    """
    recent_start_raw, recent_end_raw = date_range["recent_week"]
    previous_start_raw, previous_end_raw = date_range["previous_week"]

    recent_start = datetime.strptime(recent_start_raw, "%Y-%m-%d %H:%M:%S")
    recent_end = datetime.strptime(recent_end_raw, "%Y-%m-%d %H:%M:%S")
    previous_start = datetime.strptime(previous_start_raw, "%Y-%m-%d %H:%M:%S")
    previous_end = datetime.strptime(previous_end_raw, "%Y-%m-%d %H:%M:%S")

    # ── 1. Unsuccessful Transactions ─────────────────────────────────────────
    _progress("[CS] Querying unsuccessful transactions…")
    unsuccessful_rows = _query_unsuccessful_transactions(recent_start, recent_end)
    unsuccessful_transactions = _table_dict(
        headers=[
            "Merchant",
            "Total Transactions",
            "Failed Transactions",
            "Failure Rate %",
            "Successful Transactions",
            "Manual Resync Count",
        ],
        rows=[
            [
                str(row.get("_id", "")),
                _fmt_int(row.get("total_transactions", 0)),
                _fmt_int(row.get("failed_transactions", 0)),
                _fmt_pct(row.get("failure_rate_pct", 0)),
                _fmt_int(row.get("successful_transactions", 0)),
                _fmt_int(row.get("manual_resync_count", 0)),
            ]
            for row in unsuccessful_rows
        ],
    )

    # ── 2. Outstanding KYC ───────────────────────────────────────────────────
    _progress("[CS] Querying outstanding KYC…")
    kyc_rows = _query_outstanding_kyc(recent_start, recent_end)
    outstanding_kyc = _table_dict(
        headers=[
            "Merchant",
            "KYC Status",
            "KYC Level",
            "Missing / Issue",
            "Days Outstanding",
            "Last Activity Date",
        ],
        rows=[
            [
                str(row.get("merchant_name", "")),
                str(row.get("kyc_status", "")),
                str(row.get("kyc_level", "")),
                str(row.get("missing_issue", "")),
                str(row.get("days_outstanding", "")),
                str(row.get("last_activity_date", "")),
            ]
            for row in kyc_rows
        ],
    )

    # ── 3. Migrated Merchants ────────────────────────────────────────────────
    _progress("[CS] Querying migrated merchants…")
    migration_rows = _query_migrated_merchants(recent_start, recent_end)
    migrated_merchants = _table_dict(
        headers=[
            "Merchant",
            "Migration Date",
            "Migration Status",
            "Support Status",
            "Issue Type",
            "Open Issues",
        ],
        rows=[
            [
                str(row.get("merchant_name", "")),
                str(row.get("migration_date", "")),
                str(row.get("migration_status", "")),
                str(row.get("support_status", "")),
                str(row.get("issue_type", "")),
                _fmt_int(row.get("open_issues", 0)),
            ]
            for row in migration_rows
        ],
    )

    # ── 4. Daily Migration Count (chart) ─────────────────────────────────────
    _progress("[CS] Querying daily migration counts (this week vs last week)…")
    daily_migration_chart = _query_daily_migration_counts(
        recent_start, recent_end, previous_start, previous_end
    )

    # ── 5. Transfer Transactions Summary ─────────────────────────────────────
    _progress("[CS] Querying transfer transaction summary…")
    transfer_summary = _query_transfer_summary(recent_start, recent_end)

    _progress("[CS] All customer service data collected successfully")
    return {
        "unsuccessful_transactions": unsuccessful_transactions,
        "outstanding_kyc": outstanding_kyc,
        "migrated_merchants": migrated_merchants,
        "daily_migration_chart": daily_migration_chart,
        "transfer_summary": transfer_summary,
        "date_range": date_range,
    }


@activity.defn(name="generate_customer_service_analytics_presentation")
def generate_customer_service_analytics_presentation(
    report_name: str,
    timestamp: str,
    date_range: Dict[str, Tuple[str, str]],
    data: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Build the Customer Service Analytics PowerPoint presentation.

    Slides:
      Cover  → KPI summary cards (Total Transfers, Success Rate, Failure Rate)
      Slide 2 → Unsuccessful Transactions table
      Slide 3 → Outstanding KYC table
      Slide 4 → Migrated Merchants table
      Slide 5 → Migrated Merchants Count line chart (this week vs last week)
      Slide 6 → Transfer Transactions Summary metric cards
    """
    logger.info(
        "Generating CS Analytics presentation",
        extra={"report_name": report_name, "timestamp": timestamp},
    )

    output_dir = Path(
        _env("CS_ANALYTICS_PPT_OUTPUT_DIR")
        or _env("WEEKLY_REPORT_PPT_OUTPUT_DIR")
        or _env("NEWSLETTER_PPT_OUTPUT_DIR", "generated_reports")
    ).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    prs = SlideCreator.create_presentation_with_template_cover()
    creator = SlideCreator(prs)

    # Cover slide ─────────────────────────────────────────────────────────────
    recent_start, recent_end = data["date_range"]["recent_week"]
    report_period = _fmt_period(recent_start, recent_end)
    transfer = data.get("transfer_summary", {})

    creator.customize_template_cover(
        reporting_period=report_period,
        kpi_cards=[
            CoverKpiCardData(
                label="Total Transfers",
                value=_fmt_int(transfer.get("total_transfers", 0)),
            ),
            CoverKpiCardData(
                label="Success Rate",
                value=f"{transfer.get('success_rate', 0):.1f}%",
            ),
            CoverKpiCardData(
                label="Failure Rate",
                value=f"{transfer.get('failure_rate', 0):.1f}%",
                change_only=True,
            ),
        ],
        header_label="Weekly Report",
        brand_title="Accelerate Customer Service Analytics",
        report_title="Weekly Customer Service Analytics",
        report_description=(
            "Insights into unsuccessful transactions, outstanding KYC, "
            "merchant migration, and transfer performance for the reporting window."
        ),
    )

    # Slide 2 — Unsuccessful Transactions ─────────────────────────────────────
    unsuccessful_raw = data.get("unsuccessful_transactions", {})
    unsuccessful_slide = creator.create_slide(
        HeaderData(
            title="Unsuccessful Transactions",
            subtitle="Failed transactions ranked by failure rate — top merchants",
            show_date=True,
        ),
        footer_right_label="Weekly Customer Service Analytics",
    )
    creator.add_table_chart(
        unsuccessful_slide,
        TableDataData(
            headers=unsuccessful_raw.get("headers", []),
            rows=unsuccessful_raw.get("rows", []),
        ),
    )

    # Slide 3 — Outstanding KYC ───────────────────────────────────────────────
    kyc_raw = data.get("outstanding_kyc", {})
    kyc_slide = creator.create_slide(
        HeaderData(
            title="Outstanding KYC",
            subtitle="Merchants with pending or in-review KYC documents",
            show_date=True,
        ),
        footer_right_label="Weekly Customer Service Analytics",
    )
    creator.add_table_chart(
        kyc_slide,
        TableDataData(
            headers=kyc_raw.get("headers", []),
            rows=kyc_raw.get("rows", []),
        ),
    )

    # Slide 4 — Migrated Merchants ────────────────────────────────────────────
    migrated_raw = data.get("migrated_merchants", {})
    migrated_slide = creator.create_slide(
        HeaderData(
            title="Migrated Merchants",
            subtitle="Migration status, support status, and open issues per merchant",
            show_date=True,
        ),
        footer_right_label="Weekly Customer Service Analytics",
    )
    creator.add_table_chart(
        migrated_slide,
        TableDataData(
            headers=migrated_raw.get("headers", []),
            rows=migrated_raw.get("rows", []),
        ),
    )

    # Slide 5 — Migrated Merchants Count (line chart, this week vs last week) ─
    daily_raw = data.get("daily_migration_chart", {})
    if daily_raw.get("categories"):
        daily_slide = creator.create_slide(
            HeaderData(
                title="Migrated Merchants Count",
                subtitle="Daily migration count — this week vs last week",
                show_date=False,
            ),
            footer_right_label="Weekly Customer Service Analytics",
        )
        creator.add_line_chart(
            daily_slide,
            ChartDataData(
                categories=daily_raw["categories"],
                series=daily_raw.get("series", []),
            ),
            show_markers=True,
        )

    # Slide 6 — Transfer Transactions Summary ─────────────────────────────────
    transfer_slide = creator.create_slide(
        HeaderData(
            title="Transfer Transactions Summary",
            subtitle="Aggregate transfer metrics for the reporting window",
            show_date=True,
        ),
        footer_right_label="Weekly Customer Service Analytics",
    )
    creator.add_metrics(
        transfer_slide,
        {
            "Total Transfers": _fmt_int(transfer.get("total_transfers", 0)),
            "Successful": _fmt_int(transfer.get("successful", 0)),
            "Failed": _fmt_int(transfer.get("failed", 0)),
            "Pending": _fmt_int(transfer.get("pending", 0)),
            "Success Rate": f"{transfer.get('success_rate', 0):.1f}%",
            "Failure Rate": f"{transfer.get('failure_rate', 0):.1f}%",
            "Pending Rate": f"{transfer.get('pending_rate', 0):.1f}%",
            "Avg Processing Time": str(transfer.get("avg_processing_time", "N/A")),
            "Pending > 24hrs": _fmt_int(transfer.get("pending_gt_24hrs", 0)),
        },
        top=2.4,
        cards_per_row=3,
    )

    # Save ────────────────────────────────────────────────────────────────────
    safe_name = (
        "".join(c for c in report_name if c.isalnum() or c in ("_", "-")).strip("_")
        or "customer_service_analytics"
    )
    timestamp_safe = timestamp.replace(":", "-").replace("T", "_")
    filename = f"{safe_name}_{timestamp_safe}.pptx"
    output_path = output_dir / filename
    prs.save(str(output_path))
    logger.info("CS Analytics presentation saved", extra={"path": str(output_path)})

    return {
        "presentation_path": str(output_path),
        "local_presentation_path": str(output_path),
        "slide_count": len(prs.slides),
        "layout": "16:9",
    }


@activity.defn(name="send_customer_service_analytics_email")
def send_customer_service_analytics_email(
    report_name: str,
    timestamp: str,
    presentation: Dict[str, Any],
) -> bool:
    """Send the Customer Service Analytics presentation via configured email."""
    try:
        to_emails = _get_recipients()
        if not to_emails:
            logger.error(
                "No recipients configured — set CS_ANALYTICS_TO_EMAILS "
                "or ACCOUNT_REPORT_TO_EMAILS"
            )
            return False

        subject = f"Customer Service Analytics — {timestamp}"
        body_lines = [
            "Hello Team,",
            "",
            "Please find attached the Weekly Customer Service Analytics report.",
            "",
            f"Report    : {report_name}",
            f"Timestamp : {timestamp}",
            "",
            "Sections covered:",
            "  • Unsuccessful Transactions (failure rate ranked by merchant)",
            "  • Outstanding KYC (pending & in-review cases)",
            "  • Migrated Merchants (migration + support status)",
            "  • Migrated Merchants Daily Count (this week vs last week)",
            "  • Transfer Transactions Summary",
        ]

        presentation_path = (
            presentation.get("local_presentation_path")
            or presentation.get("presentation_path")
        )

        # Optional S3 upload
        storage = StorageService.from_env()
        if storage and presentation_path:
            try:
                s3_uri = storage.upload_file(presentation_path)
                body_lines += ["", f"S3 Link: {s3_uri}"]
            except Exception as exc:
                logger.warning("S3 upload failed: %s", exc)

        # Build attachment list
        attachments: List[Tuple[str, bytes, str]] = []
        if presentation_path:
            att = _attachment_from_path(presentation_path)
            if att:
                attachments.append(att)

        service = NotificationService.from_env()
        service.send_email(
            subject=subject,
            body="\n".join(body_lines),
            to_emails=to_emails,
            attachments=attachments,
        )

        # Clean up local file after successful send
        if presentation_path and os.path.exists(presentation_path):
            try:
                os.remove(presentation_path)
                logger.info("Deleted local presentation: %s", presentation_path)
            except Exception as exc:
                logger.warning(
                    "Could not delete local file '%s': %s", presentation_path, exc
                )

        logger.info("CS Analytics email sent to %s", to_emails)
        return True

    except Exception as exc:
        logger.error(
            "Failed to send CS Analytics email: %s\n%s",
            exc,
            traceback.format_exc(),
        )
        return False