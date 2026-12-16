"""Temporal activities for MongoDB-backed chatbot analytics."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.errors import PyMongoError
import requests
from temporalio import activity

from services.chatbot_analytics_service import calculate_mongodb_aggregate_metrics


DEFAULT_MONGODB_LIVE_COLLECTION = "imisi_conversation_monitoring_analytics"
DEFAULT_MONGODB_TICKETS_COLLECTION = "imisi_support_analytics"
CLOSED_MONGODB_STATUSES = ["closed", "complete", "completed", "done", "resolved"]


def _logger():
    return activity.logger


def _parse_datetime(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _period_bounds(days: int, period_start: str | None, period_end: str | None) -> tuple[datetime, datetime]:
    if period_start and period_end:
        start = _parse_datetime(period_start).astimezone(timezone.utc)
        end = _parse_datetime(period_end).astimezone(timezone.utc)
    else:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=max(days, 0))
    if start >= end:
        raise ValueError("MongoDB analytics period start must be earlier than period end")
    return start, end


def _mongo_settings() -> tuple[str, str, str, str, str, str]:
    load_dotenv()
    uri = (
        os.getenv("WEEKLY_REPORT_MONGODB_URI")
        or os.getenv("MONGODB_URI")
        )
    database = (
        os.getenv("WEEKLY_REPORT_MONGODB_DATABASE")
        or os.getenv("MONGODB_DATABASE")
    )
    live_collection = DEFAULT_MONGODB_LIVE_COLLECTION
    tickets_collection = DEFAULT_MONGODB_TICKETS_COLLECTION
    live_date_field = os.getenv("MONGODB_DATE_FIELD", "conversation_started")
    support_date_field = os.getenv("MONGODB_TICKET_DATE_FIELD", "created_at")
    missing = [
        name
        for name, value in {
            "weekly MongoDB URI or MONGODB_URI/MONGO_URI": uri,
            "weekly MongoDB database or MONGODB_DATABASE/MONGO_DATABASE/DB_NAME": database,
        }.items()
        if not value
    ]
    if missing:
        raise ValueError(f"Missing MongoDB settings: {', '.join(missing)}")
    return uri, database, live_collection, tickets_collection, live_date_field, support_date_field


def _string_expression(field: str, default: str = "") -> dict[str, Any]:
    return {
        "$toLower": {
            "$trim": {
                "input": {"$toString": {"$ifNull": [f"${field}", default]}}
            }
        }
    }


def _date_expression(field: str) -> dict[str, Any]:
    return {
        "$convert": {
            "input": f"${field}",
            "to": "date",
            "onError": None,
            "onNull": None,
        }
    }


def _number_expression(field: str, target: str = "double") -> dict[str, Any]:
    return {
        "$convert": {
            "input": f"${field}",
            "to": target,
            "onError": 0,
            "onNull": 0,
        }
    }


def _boolean_expression(field: str) -> dict[str, Any]:
    value = _string_expression(field)
    return {
        "$switch": {
            "branches": [
                {"case": {"$in": [value, ["true", "1", "yes", "y"]]}, "then": True},
                {"case": {"$in": [value, ["false", "0", "no", "n"]]}, "then": False},
            ],
            "default": None,
        }
    }


def _live_aggregation_pipeline(
    *,
    date_field: str,
    start: datetime,
    end: datetime,
    tickets_collection: str,
) -> list[dict[str, Any]]:
    session_value = {"$toString": {"$ifNull": ["$conversation_session", ""]}}
    customer_sender = _string_expression("sender_id")
    customer_key = {
        "$cond": [
            {"$ne": [customer_sender, ""]},
            {
                "$concat": [
                    _string_expression("tenant_id", "unknown-tenant"),
                    ":",
                    _string_expression("channel", "unknown-channel"),
                    ":",
                    customer_sender,
                ]
            },
            "",
        ]
    }
    was_escalated = _boolean_expression("was_escalated")
    return [
        {"$match": {date_field: {"$gte": start, "$lt": end}}},
        {
            "$set": {
                "__session_key": {
                    "$cond": [
                        {"$ne": [session_value, ""]},
                        session_value,
                        {"$concat": ["__missing_session:", {"$toString": "$_id"}]},
                    ]
                }
            }
        },
        {
            "$sort": {
                "__session_key": 1,
                "analytics_revision": -1,
                "updated_at": -1,
                "_id": -1,
            }
        },
        {"$group": {"_id": "$__session_key", "record": {"$first": "$$ROOT"}}},
        {"$replaceRoot": {"newRoot": "$record"}},
        {
            "$project": {
                "_id": 0,
                "conversation_session": session_value,
                "conversation_session_present": {"$ne": [session_value, ""]},
                "sender_id": customer_sender,
                "customer_key": customer_key,
                "channel": _string_expression("channel", "unknown"),
                "was_escalated": was_escalated,
                "escalation_ticket_id": _string_expression("escalation_ticket_id"),
                "original_intent": _string_expression(
                    "original_intent", ""
                ),
                "intent": _string_expression("intent", "unclassified"),
                "bot_message_count": _number_expression("bot_message_count", "int"),
                "conversation_started_date": _date_expression("conversation_started"),
                "last_message_date": _date_expression("last_message_at"),
            }
        },
        {
            "$set": {
                "original_intent": {
                    "$cond": [
                        {"$ne": ["$original_intent", ""]},
                        "$original_intent",
                        "$intent",
                    ]
                },
                "date_key": {
                    "$cond": [
                        {"$ne": ["$conversation_started_date", None]},
                        {
                            "$dateToString": {
                                "format": "%Y-%m-%d",
                                "date": "$conversation_started_date",
                                "timezone": "UTC",
                            }
                        },
                        "unknown",
                    ]
                },
                "bot_resolution_seconds": {
                    "$cond": [
                        {
                            "$and": [
                                {"$eq": ["$was_escalated", False]},
                                {"$ne": ["$conversation_started_date", None]},
                                {"$ne": ["$last_message_date", None]},
                            ]
                        },
                        {
                            "$divide": [
                                {
                                    "$subtract": [
                                        "$last_message_date",
                                        "$conversation_started_date",
                                    ]
                                },
                                1000,
                            ]
                        },
                        None,
                    ]
                },
            }
        },
        {
            "$lookup": {
                "from": tickets_collection,
                "let": {"ticket_id": "$escalation_ticket_id"},
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$and": [
                                    {"$ne": ["$$ticket_id", ""]},
                                    {
                                        "$eq": [
                                            _string_expression("clickup_ticket_id"),
                                            "$$ticket_id",
                                        ]
                                    },
                                ]
                            }
                        }
                    },
                    {
                        "$set": {
                            "conversation_session": _string_expression("conversation_session"),
                            "status": _string_expression("status"),
                        }
                    },
                    {"$sort": {"analytics_revision": -1, "updated_at": -1, "_id": -1}},
                    {"$limit": 1},
                    {"$project": {"_id": 0, "conversation_session": 1, "status": 1}},
                ],
                "as": "support_match",
            }
        },
        {
            "$set": {
                "support_match_count": {"$size": "$support_match"},
                "support_session": {
                    "$ifNull": [
                        {"$arrayElemAt": ["$support_match.conversation_session", 0]},
                        "",
                    ]
                },
                "support_is_closed": {
                    "$in": [
                        {"$arrayElemAt": ["$support_match.status", 0]},
                        CLOSED_MONGODB_STATUSES,
                    ]
                },
            }
        },
        {
            "$set": {
                "session_mismatch": {
                    "$and": [
                        {"$ne": ["$conversation_session", ""]},
                        {"$ne": ["$support_session", ""]},
                        {"$ne": ["$conversation_session", "$support_session"]},
                    ]
                }
            }
        },
        {
            "$facet": {
                "summary": [
                    {
                        "$group": {
                            "_id": None,
                            "live_conversation_count": {"$sum": 1},
                            "customer_keys": {"$addToSet": "$customer_key"},
                            "total_bot_message_count": {"$sum": "$bot_message_count"},
                            "eligible_live_conversation_count": {
                                "$sum": {"$cond": [{"$in": ["$was_escalated", [True, False]]}, 1, 0]}
                            },
                            "escalated_live_conversation_count": {
                                "$sum": {"$cond": [{"$eq": ["$was_escalated", True]}, 1, 0]}
                            },
                            "bot_only_candidate_count": {
                                "$sum": {"$cond": [{"$eq": ["$was_escalated", False]}, 1, 0]}
                            },
                            "bot_duration_sum": {
                                "$sum": {"$ifNull": ["$bot_resolution_seconds", 0]}
                            },
                            "bot_duration_count": {
                                "$sum": {"$cond": [{"$ne": ["$bot_resolution_seconds", None]}, 1, 0]}
                            },
                            "escalated_without_support_count": {
                                "$sum": {
                                    "$cond": [
                                        {"$and": [{"$eq": ["$was_escalated", True]}, {"$eq": ["$support_match_count", 0]}]},
                                        1,
                                        0,
                                    ]
                                }
                            },
                            "matched_escalation_count": {
                                "$sum": {
                                    "$cond": [
                                        {"$and": [{"$eq": ["$was_escalated", True]}, {"$gt": ["$support_match_count", 0]}]},
                                        1,
                                        0,
                                    ]
                                }
                            },
                            "conflicting_escalation_count": {
                                "$sum": {
                                    "$cond": [
                                        {"$and": [{"$eq": ["$was_escalated", False]}, {"$gt": ["$support_match_count", 0]}]},
                                        1,
                                        0,
                                    ]
                                }
                            },
                            "closed_matched_escalation_count": {
                                "$sum": {
                                    "$cond": [
                                        {"$and": [{"$eq": ["$was_escalated", True]}, "$support_is_closed"]},
                                        1,
                                        0,
                                    ]
                                }
                            },
                            "session_mismatch_count": {
                                "$sum": {"$cond": ["$session_mismatch", 1, 0]}
                            },
                            "missing_session_count": {
                                "$sum": {"$cond": [{"$eq": ["$conversation_session", ""]}, 1, 0]}
                            },
                            "missing_escalation_ticket_id_count": {
                                "$sum": {
                                    "$cond": [{"$and": [{"$eq": ["$was_escalated", True]}, {"$eq": ["$escalation_ticket_id", ""]}]}, 1, 0]
                                }
                            },
                        }
                    }
                ],
                "daily_trends": [
                    {"$group": {"_id": "$date_key", "count": {"$sum": 1}}},
                    {"$sort": {"_id": 1}},
                ],
                "platform_distribution": [
                    {"$group": {"_id": "$channel", "count": {"$sum": 1}}},
                    {"$sort": {"_id": 1}},
                ],
                "escalation_intents": [
                    {"$match": {"was_escalated": True}},
                    {"$group": {"_id": "$original_intent", "count": {"$sum": 1}}},
                    {"$sort": {"_id": 1}},
                ],
                "non_escalated_by_intent": [
                    {"$match": {"was_escalated": False}},
                    {
                        "$group": {
                            "_id": "$original_intent",
                            "count": {"$sum": 1},
                        }
                    },
                    {"$sort": {"_id": 1}},
                ],
                "repeat_customers": [
                    {"$match": {"customer_key": {"$ne": ""}}},
                    {"$group": {"_id": "$customer_key", "session_count": {"$sum": 1}}},
                    {"$match": {"session_count": {"$gt": 1}}},
                    {"$count": "count"},
                ],
                "repeat_issues": [
                    {"$match": {"customer_key": {"$ne": ""}}},
                    {"$group": {"_id": {"customer": "$customer_key", "intent": "$original_intent"}, "session_count": {"$sum": 1}}},
                    {"$match": {"session_count": {"$gt": 1}}},
                    {"$project": {"repeat_contacts": {"$subtract": ["$session_count", 1]}}},
                    {"$group": {"_id": None, "count": {"$sum": "$repeat_contacts"}}},
                ],
            }
        },
    ]


def _support_aggregation_pipeline(
    *,
    date_field: str,
    start: datetime,
    end: datetime,
    live_collection: str,
) -> list[dict[str, Any]]:
    ticket_id = _string_expression("clickup_ticket_id")
    session = _string_expression("conversation_session")
    closed_statuses = CLOSED_MONGODB_STATUSES
    return [
        {"$match": {date_field: {"$gte": start, "$lt": end}}},
        {
            "$set": {
                "__ticket_key": {
                    "$cond": [
                        {"$ne": [ticket_id, ""]},
                        ticket_id,
                        {"$concat": ["__missing_ticket:", {"$toString": "$_id"}]},
                    ]
                }
            }
        },
        {
            "$sort": {
                "__ticket_key": 1,
                "analytics_revision": -1,
                "updated_at": -1,
                "_id": -1,
            }
        },
        {"$group": {"_id": "$__ticket_key", "record": {"$first": "$$ROOT"}}},
        {"$replaceRoot": {"newRoot": "$record"}},
        {
            "$project": {
                "_id": 0,
                "clickup_ticket_id": ticket_id,
                "conversation_session": session,
                "status": _string_expression("status"),
                "escalation_reason": {"$cond": [{"$ne": [_string_expression("escalation_reason"), ""]}, _string_expression("escalation_reason"), "unclassified"]},
                "created_at_date": _date_expression("created_at"),
                "closed_at_date": _date_expression("closed_at"),
                "user_rating_score": _number_expression("user_rating_score"),
            }
        },
        {
            "$set": {
                "is_closed": {"$in": ["$status", closed_statuses]},
                "resolution_seconds": {
                    "$cond": [
                        {"$and": [{"$in": ["$status", closed_statuses]}, {"$ne": ["$created_at_date", None]}, {"$ne": ["$closed_at_date", None]}]},
                        {"$divide": [{"$subtract": ["$closed_at_date", "$created_at_date"]}, 1000]},
                        None,
                    ]
                },
                "has_rating": {"$and": [{"$gte": ["$user_rating_score", 1]}, {"$lte": ["$user_rating_score", 5]}]},
            }
        },
        {
            "$lookup": {
                "from": live_collection,
                "let": {"ticket_id": "$clickup_ticket_id"},
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$and": [
                                    {"$ne": ["$$ticket_id", ""]},
                                    {"$eq": [_string_expression("escalation_ticket_id"), "$$ticket_id"]},
                                    {"$eq": [_string_expression("was_escalated"), "true"]},
                                ]
                            }
                        }
                    },
                    {"$limit": 1},
                ],
                "as": "live_match",
            }
        },
        {
            "$facet": {
                "summary": [
                    {
                        "$group": {
                            "_id": None,
                            "support_ticket_count": {"$sum": 1},
                            "closed_ticket_count": {"$sum": {"$cond": ["$is_closed", 1, 0]}},
                            "resolution_sum": {"$sum": {"$ifNull": ["$resolution_seconds", 0]}},
                            "resolution_count": {"$sum": {"$cond": [{"$ne": ["$resolution_seconds", None]}, 1, 0]}},
                            "rating_sum": {"$sum": {"$cond": ["$has_rating", "$user_rating_score", 0]}},
                            "rating_count": {"$sum": {"$cond": ["$has_rating", 1, 0]}},
                            "positive_rating_count": {"$sum": {"$cond": [{"$and": ["$has_rating", {"$gte": ["$user_rating_score", 4]}]}, 1, 0]}},
                            "neutral_rating_count": {"$sum": {"$cond": [{"$and": ["$has_rating", {"$eq": ["$user_rating_score", 3]}]}, 1, 0]}},
                            "negative_rating_count": {"$sum": {"$cond": [{"$and": ["$has_rating", {"$lte": ["$user_rating_score", 2]}]}, 1, 0]}},
                            "matched_live_ticket_count": {"$sum": {"$cond": [{"$gt": [{"$size": "$live_match"}, 0]}, 1, 0]}},
                            "unmatched_support_ticket_count": {"$sum": {"$cond": [{"$eq": [{"$size": "$live_match"}, 0]}, 1, 0]}},
                        }
                    }
                ],
                "reasons": [
                    {"$group": {"_id": "$escalation_reason", "count": {"$sum": 1}}},
                    {"$sort": {"_id": 1}},
                ],
                "multiple_ticket_conversations": [
                    {"$match": {"conversation_session": {"$ne": ""}, "clickup_ticket_id": {"$ne": ""}}},
                    {"$group": {"_id": "$conversation_session", "ticket_ids": {"$addToSet": "$clickup_ticket_id"}}},
                    {"$project": {"ticket_count": {"$size": "$ticket_ids"}}},
                    {"$match": {"ticket_count": {"$gt": 1}}},
                    {"$count": "count"},
                ],
            }
        },
    ]


def _run_mongodb_aggregations(
    days: int,
    period_start: str | None,
    period_end: str | None,
) -> dict[str, Any]:
    uri, database_name, live_name, tickets_name, live_date_field, support_date_field = _mongo_settings()
    start, end = _period_bounds(days, period_start, period_end)
    client = None
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=15_000)
        client.admin.command("ping")
        database = client[database_name]
        live_result = next(
            database[live_name].aggregate(
                _live_aggregation_pipeline(
                    date_field=live_date_field,
                    start=start,
                    end=end,
                    tickets_collection=tickets_name,
                ),
                allowDiskUse=True,
            ),
            {},
        )
        support_result = next(
            database[tickets_name].aggregate(
                _support_aggregation_pipeline(
                    date_field=support_date_field,
                    start=start,
                    end=end,
                    live_collection=live_name,
                ),
                allowDiskUse=True,
            ),
            {},
        )
        _logger().info(
            "MongoDB chatbot aggregations completed: period=%s to %s",
            start.isoformat(),
            end.isoformat(),
        )
        return {
            "source": "mongodb",
            "database": database_name,
            "live_collection": live_name,
            "tickets_collection": tickets_name,
            "live_date_field": live_date_field,
            "support_date_field": support_date_field,
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "live": live_result,
            "support": support_result,
        }
    except PyMongoError as error:
        raise RuntimeError(f"MongoDB chatbot analytics aggregation failed: {error}") from error
    finally:
        if client is not None:
            client.close()


@activity.defn(name="calculate_chatbot_analytics")
def calculate_chatbot_analytics(
    days: int = 7,
    report_period: str = "custom",
    period_start: str | None = None,
    period_end: str | None = None,
) -> dict[str, Any]:
    """Run MongoDB aggregations and return only compact metrics to Temporal."""
    aggregate_data = _run_mongodb_aggregations(days, period_start, period_end)
    result = calculate_mongodb_aggregate_metrics(
        live_aggregate=aggregate_data.get("live", {}),
        support_aggregate=aggregate_data.get("support", {}),
        report_period=report_period,
        period_start=period_start or aggregate_data.get("period_start"),
        period_end=period_end or aggregate_data.get("period_end"),
    )
    return {
        "status": "success",
        "metrics": result,
        "extraction": {
            "source": aggregate_data["source"],
            "database": aggregate_data["database"],
            "live_collection": aggregate_data["live_collection"],
            "tickets_collection": aggregate_data["tickets_collection"],
            "live_date_field": aggregate_data["live_date_field"],
            "support_date_field": aggregate_data["support_date_field"],
            "period_start": aggregate_data["period_start"],
            "period_end": aggregate_data["period_end"],
        },
    }


def _friendly_reporting_period(metrics: dict[str, Any]) -> str:
    period_start = metrics.get("period_start")
    period_end = metrics.get("period_end")
    if not period_start or not period_end:
        return ""
    try:
        start = datetime.fromisoformat(str(period_start))
        end = datetime.fromisoformat(str(period_end)) - timedelta(microseconds=1)
    except ValueError:
        return ""
    start_date, end_date = start.date(), end.date()
    if start_date == end_date:
        return f"{start_date.strftime('%B')} {start_date.day}, {start_date.year}"
    if start_date.year == end_date.year:
        return f"{start_date.strftime('%B')} {start_date.day} - {end_date.strftime('%B')} {end_date.day}, {end_date.year}"
    return f"{start_date.strftime('%B')} {start_date.day}, {start_date.year} - {end_date.strftime('%B')} {end_date.day}, {end_date.year}"


@activity.defn(name="send_chatbot_analytics_report")
def send_chatbot_analytics_report(metrics: dict[str, Any]) -> str:
    """Send a compact daily or weekly report through the Slack webhook."""
    load_dotenv()
    webhook_url = next(
        (
            os.getenv(name, "").strip()
            for name in ("SLACK_ANALYTICS_REPORT_WEBHOOK_URL", "SLACK_REPORT_WEBHOOK_URL", "SLACK_WEBHOOK_URL")
            if os.getenv(name, "").strip()
        ),
        "",
    )
    if not webhook_url:
        _logger().info("Slack analytics webhook is not configured; delivery skipped")
        return "skipped: Slack analytics webhook is not configured"

    def display(value: Any, suffix: str = "") -> str:
        return f"{value}{suffix}" if value is not None else "N/A"

    report_period = str(metrics.get("report_period") or "").lower()
    title = f"{report_period.title()} Chatbot Analytics Report" if report_period in {"daily", "weekly"} else "Chatbot Analytics Report"
    lines = [
        f"*{title}*",
        f"- Reporting period: {_friendly_reporting_period(metrics) or 'N/A'}",
        f"- Total conversations: {metrics.get('eligible_live_conversation_count', 0)}",
        f"- Unique customers: {metrics.get('unique_customer_count', 0)}",
        # f"- Bot messages: {metrics.get('total_bot_message_count', 0)}",
        f"- Escalated conversations: {metrics.get('escalated_live_conversation_count', 0)}",
        f"- Escalation rate: {display(metrics.get('escalation_rate_pct'), '%')}",
        f"- Non-Escalated conversations: {metrics.get('bot_only_candidate_count', 0)}",
        f"- Bot resolution rate: {display(metrics.get('bot_resolution_rate_pct'), '%')}",
        f"- Closed tickets: {metrics.get('closed_record_count', 0)}",
        f"- Human closure rate: {display(metrics.get('human_closure_rate_pct'), '%')}",
        f"- Average bot resolution time: {metrics.get('average_bot_resolution_time') or 'N/A'}",
        f"- Average support resolution time: {metrics.get('average_support_resolution_time') or 'N/A'}",
        f"- CSAT: {display(metrics.get('csat_pct'), '%')}",
        "",
        "*Support Escalation by intent:*",
    ]
    breakdown = metrics.get("escalation_intent_breakdown", {}) or {}
    lines.extend(f"- {intent.title()}: {details.get('count', 0)} ({details.get('percentage', 0)}%)" for intent, details in sorted(breakdown.items()))
    if not breakdown:
        lines.append("- No escalation intents recorded")
    lines.extend(
        [
            "",
            "*Support escalation by reason:*",
        ]
    )
    reason_breakdown = metrics.get("escalation_reason_breakdown", {}) or {}
    if reason_breakdown:
        lines.extend(
            f"- {reason.replace('_', ' ').title()}: {details.get('count', 0)} "
            f"({details.get('percentage', 0)}%)"
            for reason, details in sorted(reason_breakdown.items())
        )
    else:
        lines.append("- No support escalation reasons recorded")
    lines.extend(
        [
            "",
            "*Non-escalated conversations by intent:*",
        ]
    )
    non_escalated_by_intent = metrics.get("non_escalated_conversations_by_intent", {}) or {}
    if non_escalated_by_intent:
        lines.extend(
            f"- {intent.title()}: {count}"
            for intent, count in sorted(non_escalated_by_intent.items())
        )
    else:
        lines.append("- No non-escalated conversations recorded")

    try:
        response = requests.post(webhook_url, json={"text": "\n".join(lines)}, timeout=15)
        response.raise_for_status()
    except requests.RequestException as error:
        raise RuntimeError(f"Slack analytics webhook delivery failed: {error}") from error
    _logger().info("Chatbot analytics report sent through Slack webhook")
    return "sent: Slack webhook"
