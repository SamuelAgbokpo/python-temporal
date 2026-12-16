"""MongoDB-backed chatbot reconciliation and analytics."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable


CLOSED_STATUSES = {"closed", "complete", "completed", "done", "resolved"}


def _value(row: dict[str, Any], field: str) -> Any:
    return row.get(field)


def _text(row: dict[str, Any], field: str) -> str:
    return str(_value(row, field) or "").strip()


def _normalize(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value is None or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _iso(value: Any) -> str:
    parsed = _parse_datetime(value)
    return parsed.isoformat() if parsed else ""


def _timestamp(row: dict[str, Any]) -> datetime:
    return max(
        (
            parsed
            for field in ("updated_at", "last_message_at", "created_at", "conversation_started")
            if (parsed := _parse_datetime(_value(row, field))) is not None
        ),
        default=datetime.min.replace(tzinfo=timezone.utc),
    )


def _revision(row: dict[str, Any]) -> int:
    try:
        return int(_value(row, "analytics_revision") or 0)
    except (TypeError, ValueError):
        return 0


def _latest(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    return max(rows, key=lambda row: (_revision(row), _timestamp(row)), default={})


def _session_key(row: dict[str, Any], fallback: str) -> str:
    session = _text(row, "conversation_session")
    return f"session:{_normalize(session)}" if session else fallback


def _ticket_key(row: dict[str, Any], index: int) -> str:
    ticket_id = _normalize(row.get("clickup_ticket_id"))
    session = _normalize(row.get("conversation_session"))
    if ticket_id:
        return f"ticket:{ticket_id}:{session}"
    record_id = _text(row, "_id")
    return f"record:{record_id or index}"


def _escalation_ticket_id(row: dict[str, Any]) -> str:
    """Return the escalation ID from the live monitoring record."""
    return _normalize(row.get("escalation_ticket_id"))


def _support_ticket_id(row: dict[str, Any]) -> str:
    """Return the ClickUp ticket ID from the support record."""
    return _normalize(row.get("clickup_ticket_id"))


def _escalation_reason(row: dict[str, Any]) -> str:
    """Return a normalized support-ticket escalation reason."""
    return _normalize(row.get("escalation_reason")) or "unclassified"


def _closed(row: dict[str, Any]) -> bool:
    return _normalize(_value(row, "status")) in CLOSED_STATUSES


def _customer_key(row: dict[str, Any]) -> str:
    sender = _normalize(_value(row, "sender_id"))
    if not sender:
        return ""
    tenant = _normalize(_value(row, "tenant_id")) or "unknown-tenant"
    channel = _normalize(_value(row, "channel")) or "unknown-channel"
    return f"{tenant}:{channel}:{sender}"


def _integer(row: dict[str, Any], field: str) -> int:
    try:
        return int(_value(row, field) or 0)
    except (TypeError, ValueError):
        return 0


def _rating(value: Any) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if 1 <= parsed <= 5 else None


def _boolean(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    normalized = _normalize(value)
    if normalized in {"true", "1", "yes", "y"}:
        return True
    if normalized in {"false", "0", "no", "n"}:
        return False
    return None


def _percentage(numerator: int | float, denominator: int | float) -> float | None:
    return round(numerator / denominator * 100, 2) if denominator else None


def _duration_seconds(start: Any, end: Any) -> float | None:
    start_dt = _parse_datetime(start)
    end_dt = _parse_datetime(end)
    if not start_dt or not end_dt or end_dt < start_dt:
        return None
    return round((end_dt - start_dt).total_seconds(), 2)


def _format_duration(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    minutes, remaining_seconds = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m {remaining_seconds}s"


def _deduplicate_tickets(ticket_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for index, row in enumerate(ticket_records):
        grouped[_ticket_key(row, index)].append(row)
    return [_latest(rows) for rows in grouped.values()]


def build_mongodb_lifecycle(
    live_records: list[dict[str, Any]],
    ticket_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build lifecycle groups using the escalation ticket ID as the link.

    ``conversation_session`` is retained for diagnostics, but it is not a
    prerequisite for linking an escalated live record to its support ticket.
    The escalation ticket ID is the stable cross-system identifier.
    """
    live_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for index, row in enumerate(live_records):
        live_groups[_session_key(row, f"live-record:{index}")].append(row)

    deduplicated_tickets = _deduplicate_tickets(ticket_records)
    ticket_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ticket_match_methods: dict[str, list[str]] = defaultdict(list)
    live_escalation_ids: dict[str, set[str]] = {}
    live_groups_by_ticket_id: dict[str, set[str]] = defaultdict(set)
    for live_group_key, live_rows_for_key in live_groups.items():
        latest_live = _latest(live_rows_for_key)
        live_escalation_ids[live_group_key] = (
            {_escalation_ticket_id(latest_live)}
            if _boolean(latest_live.get("was_escalated")) is True
            and _escalation_ticket_id(latest_live)
            else set()
        )
        for ticket_id in live_escalation_ids[live_group_key]:
            live_groups_by_ticket_id[ticket_id].add(live_group_key)

    for index, row in enumerate(deduplicated_tickets):
        ticket_id = _support_ticket_id(row)
        candidate_groups = live_groups_by_ticket_id.get(ticket_id, set()) if ticket_id else set()
        if len(candidate_groups) == 1:
            target_key = next(iter(candidate_groups))
            match_method = "ticket_id_only"
        elif len(candidate_groups) > 1:
            target_key = f"ticket-record:{index}"
            match_method = "ambiguous_ticket_id"
        else:
            target_key = f"ticket-record:{index}"
            match_method = "unmatched"
        ticket_groups[target_key].append(row)
        ticket_match_methods[target_key].append(match_method)

    lifecycle: list[dict[str, Any]] = []
    for group_key in sorted(set(live_groups) | set(ticket_groups)):
        live_rows = live_groups.get(group_key, [])
        tickets = ticket_groups.get(group_key, [])
        live = _latest(live_rows)
        first_ticket = tickets[0] if tickets else {}
        match_methods = sorted(set(ticket_match_methods.get(group_key, [])))
        closed_tickets = [ticket for ticket in tickets if _closed(ticket)]
        ticket_ids = [_text(ticket, "clickup_ticket_id") for ticket in tickets if _text(ticket, "clickup_ticket_id")]
        durations = [
            duration
            for ticket in closed_tickets
            if (duration := _duration_seconds(ticket.get("created_at"), ticket.get("closed_at"))) is not None
        ]
        ratings = [score for ticket in tickets if (score := _rating(ticket.get("user_rating_score"))) is not None]
        if not tickets and (score := _rating(live.get("user_rating_score"))) is not None:
            ratings.append(score)

        source_session = (
            _text(live, "conversation_session")
            or _text(first_ticket, "conversation_session")
            or f"unidentified:{group_key}"
        )
        was_escalated = _boolean(live.get("was_escalated")) if live_rows else None
        has_support_tickets = bool(tickets)
        is_bot_only = bool(live_rows) and was_escalated is False
        is_escalated = bool(live_rows) and was_escalated is True
        live_session = _text(live, "conversation_session")
        session_mismatch = bool(
            live_session
            and any(
                _text(ticket, "conversation_session")
                and _text(ticket, "conversation_session") != live_session
                for ticket in tickets
            )
        )
        bot_duration = (
            _duration_seconds(live.get("conversation_started"), live.get("last_message_at"))
            if is_bot_only else None
        )
        closed_at = max(
            (ticket.get("closed_at") for ticket in closed_tickets),
            key=lambda value: _parse_datetime(value) or datetime.min.replace(tzinfo=timezone.utc),
            default=None,
        )
        lifecycle.append({
            "lifecycle_key": group_key,
            "conversation_session": source_session,
            "has_live_conversation": bool(live_rows),
            "has_support_tickets": has_support_tickets,
            "has_escalation_record": is_escalated,
            "was_escalated": was_escalated,
            "has_closed_record": bool(closed_tickets),
            "bot_only": is_bot_only,
            "escalated": is_escalated,
            "lifecycle_state": (
                "bot_only" if is_bot_only else
                "escalated_closed" if is_escalated and closed_tickets else
                "escalated_open" if is_escalated else
                "live" if live_rows else
                "support_record_without_live_conversation"
            ),
            "sender_id": _text(live, "sender_id") or _text(first_ticket, "sender_id"),
            "tenant_id": _text(live, "tenant_id") or _text(first_ticket, "tenant_id"),
            "channel": _text(live, "channel") or _text(first_ticket, "channel"),
            "original_intent": _text(live, "original_intent"),
            "escalation_ticket_id": _text(live, "escalation_ticket_id"),
            "conversation_session_missing": not bool(_text(live, "conversation_session")),
            "session_mismatch": session_mismatch,
            "conversation_started": _iso(live.get("conversation_started") or first_ticket.get("conversation_started")),
            "last_message_at": _iso(live.get("last_message_at") or first_ticket.get("last_message_at")),
            "created_at": _iso(first_ticket.get("created_at") or live.get("created_at")),
            "closed_at": _iso(closed_at),
            "bot_message_count": _integer(live, "bot_message_count"),
            "ticket_count": len(tickets),
            "closed_ticket_count": len(closed_tickets),
            "clickup_ticket_ids": ";".join(ticket_ids),
            "statuses": ";".join(sorted({_text(ticket, "status") for ticket in tickets if _text(ticket, "status")})),
            "support_match_methods": ";".join(match_methods),
            "support_ticket_reasons": [
                {
                    "clickup_ticket_id": _text(ticket, "clickup_ticket_id"),
                    "escalation_reason": _escalation_reason(ticket),
                }
                for ticket in tickets
            ],
            "resolution_durations_seconds": durations,
            "bot_durations_seconds": [bot_duration] if bot_duration is not None else [],
            "user_rating_scores": ratings,
            "record_count": len(live_rows) + len(tickets),
        })
    return lifecycle


def _intent_breakdown(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[row.get("original_intent") or "unclassified"] += 1
    total = sum(counts.values())
    return {
        intent: {"count": count, "percentage": _percentage(count, total) or 0.0}
        for intent, count in sorted(counts.items())
    }


def _non_escalated_by_intent(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        if row.get("was_escalated") is False:
            intent = (
                _normalize(row.get("original_intent"))
                or _normalize(row.get("intent"))
                or "unclassified"
            )
            counts[intent] += 1
    return dict(sorted(counts.items()))


def _support_escalation_reason_breakdown(
    lifecycle: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Group distinct support tickets by their escalation reason."""
    reasons_by_ticket: dict[str, str] = {}
    for row in lifecycle:
        for ticket in row.get("support_ticket_reasons", []):
            ticket_id = _normalize(ticket.get("clickup_ticket_id"))
            if ticket_id:
                reasons_by_ticket[ticket_id] = (
                    _normalize(ticket.get("escalation_reason")) or "unclassified"
                )

    counts: dict[str, int] = defaultdict(int)
    for reason in reasons_by_ticket.values():
        counts[reason] += 1
    total = sum(counts.values())
    return {
        reason: {
            "count": count,
            "percentage": _percentage(count, total) or 0.0,
        }
        for reason, count in sorted(counts.items())
    }


def _feedback_metrics(lifecycle: list[dict[str, Any]]) -> dict[str, Any]:
    ratings = [rating for row in lifecycle for rating in row.get("user_rating_scores", [])]
    positive = sum(rating >= 4 for rating in ratings)
    neutral = sum(rating == 3 for rating in ratings)
    negative = sum(rating <= 2 for rating in ratings)
    return {
        "csat_response_count": len(ratings),
        "average_csat_score": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "csat_pct": _percentage(positive, len(ratings)),
        "positive_feedback_count": positive,
        "positive_feedback_pct": _percentage(positive, len(ratings)),
        "neutral_feedback_count": neutral,
        "neutral_feedback_pct": _percentage(neutral, len(ratings)),
        "negative_feedback_count": negative,
        "negative_feedback_pct": _percentage(negative, len(ratings)),
    }


def calculate_mongodb_metrics(lifecycle: list[dict[str, Any]]) -> dict[str, Any]:
    live = [row for row in lifecycle if row["has_live_conversation"]]
    eligible_live = [row for row in live if row["was_escalated"] in {True, False}]
    escalated = [row for row in eligible_live if row["was_escalated"] is True]
    bot_only = [row for row in eligible_live if row["was_escalated"] is False]
    closed_escalated = [row for row in escalated if row["has_closed_record"]]
    closed_ticket_count = sum(row["closed_ticket_count"] for row in lifecycle)
    ticket_count = sum(row["ticket_count"] for row in lifecycle)
    matched_ticket_count = sum(row["ticket_count"] for row in live if row["has_support_tickets"])
    unmatched_ticket_count = sum(row["ticket_count"] for row in lifecycle if not row["has_live_conversation"])
    escalated_without_ticket_count = sum(
        row["was_escalated"] is True and not row["has_support_tickets"]
        for row in live
    )
    conflicting_escalation_count = sum(
        row["was_escalated"] is False and row["has_support_tickets"]
        for row in live
    )
    multiple_ticket_conversation_count = sum(row["ticket_count"] > 1 for row in live)
    exact_matched_ticket_count = sum(
        row["ticket_count"]
        for row in live
        if "ticket_id_only" in row["support_match_methods"].split(";")
    )
    bot_durations = [duration for row in bot_only for duration in row.get("bot_durations_seconds", [])]
    support_resolution_durations = [
        duration for row in lifecycle for duration in row.get("resolution_durations_seconds", [])
    ]

    daily: dict[str, int] = defaultdict(int)
    channels: dict[str, int] = defaultdict(int)
    intents: dict[str, int] = defaultdict(int)
    for row in live:
        daily[row["conversation_started"][:10] or "unknown"] += 1
        channels[_normalize(row["channel"]) or "unknown"] += 1
    for row in escalated:
        intents[row["original_intent"] or "unclassified"] += 1

    customer_sessions: dict[str, set[str]] = defaultdict(set)
    issue_sessions: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in live:
        customer = _customer_key(row)
        session = row["conversation_session"]
        intent = row["original_intent"]
        if customer and session:
            customer_sessions[customer].add(session)
            if intent:
                issue_sessions[(customer, intent)].add(session)
    repeat_customers = {customer for customer, sessions in customer_sessions.items() if len(sessions) > 1}
    repeat_issue_contacts = sum(len(sessions) - 1 for sessions in issue_sessions.values() if len(sessions) > 1)
    eligible_live_count = len(eligible_live)
    resolved_conversations = len(bot_only) + len(closed_escalated)
    average_bot_resolution_seconds = round(sum(bot_durations) / len(bot_durations), 2) if bot_durations else None
    average_support_resolution_seconds = (
        round(sum(support_resolution_durations) / len(support_resolution_durations), 2)
        if support_resolution_durations else None
    )
    feedback = _feedback_metrics(lifecycle)
    escalation_intent_breakdown = _intent_breakdown(escalated)
    non_escalated_by_intent = _non_escalated_by_intent(eligible_live)
    escalation_reason_breakdown = _support_escalation_reason_breakdown(lifecycle)
    total_customers = len(customer_sessions)

    return {
        "live_conversation_count": len(live),
        "lifecycle_group_count": len(lifecycle),
        "unique_customer_count": total_customers,
        "total_bot_message_count": sum(row["bot_message_count"] for row in live),
        "total_live_message_count": None,
        "escalated_live_conversation_count": len(escalated),
        "eligible_live_conversation_count": eligible_live_count,
        "closed_record_count": closed_ticket_count,
        "closed_escalation_count": closed_ticket_count,
        "escalation_rate_pct": _percentage(len(escalated), eligible_live_count),
        "human_closure_rate_pct": _percentage(closed_ticket_count, ticket_count),
        "bot_only_candidate_count": len(bot_only),
        "bot_only_completion_rate_pct": _percentage(len(bot_only), eligible_live_count),
        "bot_resolution_rate_pct": _percentage(len(bot_only), eligible_live_count),
        "matched_support_ticket_count": matched_ticket_count,
        "exact_matched_support_ticket_count": exact_matched_ticket_count,
        "unmatched_support_ticket_count": unmatched_ticket_count,
        "escalated_live_without_support_ticket_count": escalated_without_ticket_count,
        "conflicting_escalation_count": conflicting_escalation_count,
        "multiple_ticket_conversation_count": multiple_ticket_conversation_count,
        "average_bot_resolution_time_seconds": average_bot_resolution_seconds,
        "average_bot_resolution_time": _format_duration(average_bot_resolution_seconds),
        "average_support_resolution_time_seconds": average_support_resolution_seconds,
        "average_support_resolution_time": _format_duration(average_support_resolution_seconds),
        "daily_trends": dict(sorted(daily.items())),
        "platform_distribution": dict(sorted(channels.items())),
        "intent_distribution": dict(sorted(intents.items())),
        "escalation_intent_distribution": dict(sorted(intents.items())),
        "escalation_intent_percentage_distribution": {
            intent: details["percentage"] for intent, details in escalation_intent_breakdown.items()
        },
        "escalation_intent_breakdown": escalation_intent_breakdown,
        "non_escalated_conversations_by_intent": non_escalated_by_intent,
        "escalation_reason_breakdown": escalation_reason_breakdown,
        "repeat_customer_count": len(repeat_customers),
        "repeat_customer_rate_pct": _percentage(len(repeat_customers), total_customers),
        "repeat_issue_contact_count": repeat_issue_contacts,
        "repeat_issue_rate_pct": _percentage(repeat_issue_contacts, resolved_conversations),
        "resolved_conversation_count": resolved_conversations,
        **feedback,
        "notes": [
            "Escalation and bot-only metrics use live records with was_escalated=true or false.",
            "Support records are linked by escalation_ticket_id/clickup_ticket_id; conversation_session mismatches are reported diagnostically.",
            "Average bot resolution time is last_message_at minus conversation_started for was_escalated=false records.",
            "Average support resolution time is closed_at minus created_at for closed support tickets.",
            "Support escalation reasons are grouped from distinct clickup_ticket_id values.",
            "Total message count is unavailable; total_bot_message_count is reported from bot_message_count.",
            "Intent breakdowns use original_intent from the live conversation records.",
            "Repeat issue rate uses sender_id plus original_intent and is an approximation until a stable issue ID exists.",
        ],
    }


def build_mongodb_data_quality_report(
    lifecycle: list[dict[str, Any]],
    live_record_count: int,
    ticket_record_count: int,
) -> list[dict[str, Any]]:
    live = [row for row in lifecycle if row["has_live_conversation"]]
    support_only = [row for row in lifecycle if not row["has_live_conversation"]]
    checks = [
        ("live_records_retrieved", live_record_count, live_record_count),
        ("support_records_retrieved", ticket_record_count, ticket_record_count),
        ("lifecycle_groups", len(lifecycle), len(lifecycle)),
        ("live_conversations_reconciled", len(live), len(live)),
        ("live_conversations_with_support_match", sum(row["has_support_tickets"] for row in live), len(live)),
        ("live_conversations_marked_escalated", sum(row["was_escalated"] is True for row in live), len(live)),
        ("bot_only_live_conversations", sum(row["bot_only"] for row in live), len(live)),
        ("escalated_live_conversations_without_support", sum(row["was_escalated"] is True and not row["has_support_tickets"] for row in live), len(live)),
        ("live_conversations_missing_session", sum(row["conversation_session_missing"] for row in live), len(live)),
        ("matched_records_with_session_mismatch", sum(row["session_mismatch"] for row in live), len(live)),
        ("support_groups_without_live_conversation", len(support_only), len(lifecycle)),
        ("conversations_with_customer_identity", sum(bool(_customer_key(row)) for row in live), len(live)),
        ("conversations_with_original_intent", sum(bool(row["original_intent"]) for row in live), len(live)),
    ]
    return [
        {
            "check": name,
            "present": present,
            "total": total,
            "coverage_pct": round(present / total * 100, 2) if total else 0.0,
        }
        for name, present, total in checks
    ]


def build_mongodb_ticket_cross_reference(lifecycle: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "conversation_session": row["conversation_session"],
            "live_record_present": row["has_live_conversation"],
            "support_record_count": row["ticket_count"],
            "clickup_ticket_ids": row["clickup_ticket_ids"],
            "escalation_ticket_id": row["escalation_ticket_id"],
            "support_match_methods": row["support_match_methods"],
            "relationship": (
                "bot_only" if row["bot_only"] else
                "live_to_support" if row["has_live_conversation"] and row["has_support_tickets"] else
                "escalated_without_support" if row["was_escalated"] is True else
                "support_only"
            ),
        }
        for row in lifecycle
    ]


def analyze_mongodb_chatbot_data(
    live_records: list[dict[str, Any]],
    ticket_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Reconcile the two MongoDB collections and calculate all metrics."""
    lifecycle = build_mongodb_lifecycle(live_records, ticket_records)
    return {
        "lifecycle": lifecycle,
        "metrics": calculate_mongodb_metrics(lifecycle),
        "data_quality": build_mongodb_data_quality_report(lifecycle, len(live_records), len(ticket_records)),
        "ticket_cross_reference": build_mongodb_ticket_cross_reference(lifecycle),
    }


def _aggregate_first(aggregate: dict[str, Any], key: str) -> dict[str, Any]:
    values = aggregate.get(key) or []
    return values[0] if values else {}


def _aggregate_count(aggregate: dict[str, Any], key: str) -> int:
    values = aggregate.get(key) or []
    return int(values[0].get("count", 0)) if values else 0


def _aggregate_breakdown(
    rows: list[dict[str, Any]],
    total: int,
    label_field: str = "_id",
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        label = _normalize(row.get(label_field)) or "unclassified"
        count = int(row.get("count", 0))
        result[label] = {
            "count": count,
            "percentage": _percentage(count, total) or 0.0,
        }
    return dict(sorted(result.items()))


def calculate_mongodb_aggregate_metrics(
    *,
    live_aggregate: dict[str, Any],
    support_aggregate: dict[str, Any],
    report_period: str,
    period_start: str | None,
    period_end: str | None,
) -> dict[str, Any]:
    """Convert compact MongoDB aggregation output into report metrics."""
    live = _aggregate_first(live_aggregate, "summary")
    support = _aggregate_first(support_aggregate, "summary")

    live_count = int(live.get("live_conversation_count", 0))
    customer_keys = [key for key in live.get("customer_keys", []) if key]
    eligible_count = int(live.get("eligible_live_conversation_count", 0))
    escalated_count = int(live.get("escalated_live_conversation_count", 0))
    bot_only_count = int(live.get("bot_only_candidate_count", 0))
    support_count = int(support.get("support_ticket_count", 0))
    closed_count = int(support.get("closed_ticket_count", 0))
    matched_support_count = int(support.get("matched_live_ticket_count", 0))
    unmatched_support_count = int(support.get("unmatched_support_ticket_count", 0))

    bot_duration_count = int(live.get("bot_duration_count", 0))
    bot_duration_sum = float(live.get("bot_duration_sum", 0) or 0)
    average_bot_seconds = (
        round(bot_duration_sum / bot_duration_count, 2)
        if bot_duration_count else None
    )
    resolution_count = int(support.get("resolution_count", 0))
    resolution_sum = float(support.get("resolution_sum", 0) or 0)
    average_support_seconds = (
        round(resolution_sum / resolution_count, 2)
        if resolution_count else None
    )

    rating_count = int(support.get("rating_count", 0))
    rating_sum = float(support.get("rating_sum", 0) or 0)
    positive_count = int(support.get("positive_rating_count", 0))
    neutral_count = int(support.get("neutral_rating_count", 0))
    negative_count = int(support.get("negative_rating_count", 0))

    escalation_intents = _aggregate_breakdown(
        live_aggregate.get("escalation_intents", []),
        escalated_count,
    )
    escalation_reasons = _aggregate_breakdown(
        support_aggregate.get("reasons", []),
        support_count,
    )
    non_escalated_by_intent: dict[str, int] = {}
    for row in live_aggregate.get("non_escalated_by_intent", []):
        intent = _normalize(row.get("_id")) or "unclassified"
        non_escalated_by_intent[intent] = int(row.get("count", 0))

    daily_trends = {
        str(row.get("_id") or "unknown"): int(row.get("count", 0))
        for row in live_aggregate.get("daily_trends", [])
    }
    platform_distribution = {
        str(row.get("_id") or "unknown"): int(row.get("count", 0))
        for row in live_aggregate.get("platform_distribution", [])
    }
    closed_matched_count = int(live.get("closed_matched_escalation_count", 0))
    resolved_count = bot_only_count + closed_matched_count

    return {
        "report_period": report_period,
        "period_start": period_start,
        "period_end": period_end,
        "live_conversation_count": live_count,
        "lifecycle_group_count": live_count + unmatched_support_count,
        "unique_customer_count": len(set(customer_keys)),
        "total_bot_message_count": int(live.get("total_bot_message_count", 0)),
        "total_live_message_count": None,
        "escalated_live_conversation_count": escalated_count,
        "eligible_live_conversation_count": eligible_count,
        "closed_record_count": closed_count,
        "closed_escalation_count": closed_count,
        "escalation_rate_pct": _percentage(escalated_count, eligible_count),
        "human_closure_rate_pct": _percentage(closed_count, support_count),
        "bot_only_candidate_count": bot_only_count,
        "bot_only_completion_rate_pct": _percentage(bot_only_count, eligible_count),
        "bot_resolution_rate_pct": _percentage(bot_only_count, eligible_count),
        "matched_support_ticket_count": matched_support_count,
        "exact_matched_support_ticket_count": matched_support_count,
        "unmatched_support_ticket_count": unmatched_support_count,
        "escalated_live_without_support_ticket_count": int(live.get("escalated_without_support_count", 0)),
        "conflicting_escalation_count": int(live.get("conflicting_escalation_count", 0)),
        "multiple_ticket_conversation_count": _aggregate_count(support_aggregate, "multiple_ticket_conversations"),
        "session_mismatch_count": int(live.get("session_mismatch_count", 0)),
        "missing_session_count": int(live.get("missing_session_count", 0)),
        "missing_escalation_ticket_id_count": int(live.get("missing_escalation_ticket_id_count", 0)),
        "average_bot_resolution_time_seconds": average_bot_seconds,
        "average_bot_resolution_time": _format_duration(average_bot_seconds),
        "average_support_resolution_time_seconds": average_support_seconds,
        "average_support_resolution_time": _format_duration(average_support_seconds),
        "daily_trends": dict(sorted(daily_trends.items())),
        "platform_distribution": dict(sorted(platform_distribution.items())),
        "intent_distribution": {
            intent: details["count"] for intent, details in escalation_intents.items()
        },
        "escalation_intent_distribution": {
            intent: details["count"] for intent, details in escalation_intents.items()
        },
        "escalation_intent_percentage_distribution": {
            intent: details["percentage"] for intent, details in escalation_intents.items()
        },
        "escalation_intent_breakdown": escalation_intents,
        "non_escalated_conversations_by_intent": dict(sorted(non_escalated_by_intent.items())),
        "escalation_reason_breakdown": escalation_reasons,
        "repeat_customer_count": _aggregate_count(live_aggregate, "repeat_customers"),
        "repeat_customer_rate_pct": _percentage(
            _aggregate_count(live_aggregate, "repeat_customers"),
            len(set(customer_keys)),
        ),
        "repeat_issue_contact_count": int(
            (_aggregate_first(live_aggregate, "repeat_issues").get("count", 0))
        ),
        "repeat_issue_rate_pct": _percentage(
            int((_aggregate_first(live_aggregate, "repeat_issues").get("count", 0))),
            resolved_count,
        ),
        "resolved_conversation_count": resolved_count,
        "csat_response_count": rating_count,
        "average_csat_score": round(rating_sum / rating_count, 2) if rating_count else None,
        "csat_pct": _percentage(positive_count, rating_count),
        "positive_feedback_count": positive_count,
        "positive_feedback_pct": _percentage(positive_count, rating_count),
        "neutral_feedback_count": neutral_count,
        "neutral_feedback_pct": _percentage(neutral_count, rating_count),
        "negative_feedback_count": negative_count,
        "negative_feedback_pct": _percentage(negative_count, rating_count),
        "notes": [
            "Metrics are calculated by MongoDB aggregation pipelines over the complete reporting period.",
            "Escalated support records are linked by escalation_ticket_id and clickup_ticket_id.",
            "Conversation-session mismatches are reported diagnostically and do not block ticket matching.",
            "Average bot resolution time is last_message_at minus conversation_started for bot-only records.",
            "Average support resolution time is closed_at minus created_at for closed support tickets.",
            "Support escalation reasons are grouped by distinct ClickUp ticket IDs.",
        ],
    }
