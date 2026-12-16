"""Discover and profile chatbot conversations across three Slack channels.

Live usage:
    python retrieve_slack_messages.py --days 7 --limit 50

Safe local test:
    python retrieve_slack_messages.py --fixture-dir fixtures/slack

Required live environment variables:
    SLACK_BOT_TOKEN
    SLACK_BOT_CONVERSATIONS_CHANNEL_ID
    SLACK_ESCALATIONS_CHANNEL_ID
    SLACK_CLOSED_TICKETS_CHANNEL_ID
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError


LOG = logging.getLogger("slack_discovery")
CHANNEL_NAMES = ("bot_conversations", "escalations", "closed_tickets")
FIELD_PATTERNS = {
    "ticket_id": r"new\s+support\s+ticket|ticket\s*id|ticket",
    "customer_id": r"customer\s*id",
    "customer_name": r"customer(?!\s*(?:id|number))",
    "customer_number": r"customer\s*number",
    "phone_number": r"phone\s*number|phone",
    "email": r"email",
    "account_number": r"account\s*number",
    "intent": r"intent",
    "platform": r"platform|channel",
    "priority": r"priority",
    "assigned_to": r"assigned\s*to|assignee",
    "summary": r"summary",
    "resolution_status": r"resolution(?:\s|_)*status|status",
    "closed_by": r"ticket\s+closed\s+by|closed\s+by",
}


def parse_ts(value: Any) -> datetime | None:
    try:
        if value is None:
            return None
        text = str(value)
        if "T" in text:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def iso_ts(value: Any) -> str | None:
    parsed = parse_ts(value)
    return parsed.isoformat() if parsed else None


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({field: row.get(field) for field in fields} for row in rows)


def message_text(message: dict[str, Any]) -> str:
    parts: list[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            if isinstance(value.get("text"), str):
                parts.append(value["text"])
            elif isinstance(value.get("text"), dict):
                visit(value["text"])
            if isinstance(value.get("plain_text"), str):
                parts.append(value["plain_text"])
            if isinstance(value.get("url"), str):
                parts.append(value["url"])
            for key in ("blocks", "fields", "elements", "attachments"):
                if key in value:
                    visit(value[key])

    if message.get("text"):
        parts.append(str(message["text"]))
    visit(message.get("blocks", []))
    visit(message.get("attachments", []))
    unique_parts = list(dict.fromkeys(part.strip() for part in parts if part and part.strip()))
    return "\n".join(unique_parts)


def retry_call(api_call, **kwargs):
    for attempt in range(4):
        try:
            return api_call(**kwargs)
        except SlackApiError as error:
            if error.response.get("error") == "ratelimited":
                retry_after = int(error.response.headers.get("Retry-After", "5"))
                LOG.warning("Slack rate limit; waiting %s seconds", retry_after)
                time.sleep(retry_after)
                continue
            raise
        except (ConnectionError, TimeoutError):
            if attempt == 3:
                raise
            time.sleep(2**attempt)
    raise RuntimeError("Slack request failed after retries")


def fetch_history(
    client: WebClient,
    channel_id: str,
    oldest: datetime,
    limit: int,
    latest: datetime | None = None,
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    cursor = None
    while len(messages) < limit:
        history_args = {
            "channel": channel_id,
            "oldest": str(oldest.timestamp()),
            "limit": min(200, limit - len(messages)),
            "cursor": cursor,
        }
        if latest is not None:
            history_args["latest"] = str(latest.timestamp())
            history_args["inclusive"] = False
        response = retry_call(client.conversations_history, **history_args)
        messages.extend(response.get("messages", []))
        cursor = response.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    return messages[:limit]


def fetch_replies(client: WebClient, channel_id: str, thread_ts: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    cursor = None
    while True:
        response = retry_call(client.conversations_replies, channel=channel_id, ts=thread_ts, limit=200, cursor=cursor)
        messages.extend(response.get("messages", []))
        cursor = response.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            return messages


def reconstruct_threads(client: WebClient | None, channel_id: str, roots: list[dict[str, Any]], fixture_threads: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if fixture_threads is not None:
        selected = fixture_threads[: len(roots) or None]
        return [thread for thread in selected if is_content_root(thread.get("root", {}))]
    threads = []
    for root in roots:
        replies = fetch_replies(client, channel_id, root["ts"]) if root.get("reply_count") else [root]
        threads.append({"root": root, "messages": replies})
    return threads


def is_content_root(message: dict[str, Any]) -> bool:
    return message.get("subtype") not in {"channel_join", "channel_leave", "channel_topic", "channel_purpose", "bot_add", "bot_remove"}


def extract_field(text: str, field: str) -> str | None:
    label = FIELD_PATTERNS[field]
    match = re.search(rf"(?im)^\s*(?:[*_`-]*\s*)?(?:{label})\s*[:=-]\s*([^\n]+)", text)
    return match.group(1).strip().strip("*_`") if match else None


def extract_ticket_id(text: str) -> str | None:
    patterns = (
        r"https?://(?:app\.)?clickup\.com/t/([A-Za-z0-9_-]+)",
        r"(?:new\s+support\s+ticket|closed\s+support\s+ticket)\s*:\s*([A-Za-z0-9_-]+)",
        r"\bLive\s+Conversation\s*:\s*[^\n:]+:[^\n:]+:([A-Za-z0-9_-]+)",
        r"\bTicket\s+(?!closed\b|has\b|is\b)([A-Za-z0-9_-]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return match.group(1)
    return None


def extract_clickup_ticket_ids(text: str) -> list[str]:
    """Extract every support/ClickUp ticket ID mentioned in a thread.

    A bot conversation can create more than one support ticket over its
    lifetime. The first ticket is not sufficient for reconciliation, so this
    function deliberately returns all ticket IDs in message order.
    """
    patterns = (
        r"https?://(?:app\.)?clickup\.com/t/([A-Za-z0-9_-]+)",
        r"\bsupport\s+ticket\b.*?\b(?:with\s+)?ID\s+[*_`'\"]*([A-Za-z0-9_-]+)",
        r"\bexisting\s+ticket\b\s*[*_`'\"]*([A-Za-z0-9_-]+)",
        r"\b(?:new\s+|closed\s+)?support\s+ticket\s*[:#]\s*[*_`'\"]*([A-Za-z0-9_-]+)",
        r"\bticket\s+((?!has\b|is\b|closed\b)[A-Za-z0-9_-]+)",
    )
    identifiers: list[str] = []
    seen: set[str] = set()
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I | re.S):
            identifier = match.group(1).strip().strip("*_`'\"")
            if not identifier or identifier.casefold().startswith("tkt-"):
                continue
            normalized = identifier.casefold()
            if normalized not in seen:
                seen.add(normalized)
                identifiers.append(identifier)
    return identifiers


def extract_conversation_ticket_id(text: str) -> str | None:
    """Extract the TKT reference used by Live Conversation records."""
    match = re.search(r"\b(TKT-[A-Za-z0-9_-]+)\b", text, re.I)
    return match.group(1) if match else None


def extract_clickup_id(text: str) -> str | None:
    match = re.search(r"https?://(?:app\.)?clickup\.com/t/([A-Za-z0-9_-]+)", text, re.I)
    return match.group(1) if match else None


def extract_phone_number(text: str) -> str | None:
    match = re.search(r"(?<!\w)(\+\d[\d\s().-]{7,}\d)", text)
    return re.sub(r"[\s().-]", "", match.group(1)) if match else None


def classify_sender(message: dict[str, Any]) -> str:
    subtype = message.get("subtype")
    if message.get("bot_id") or message.get("bot_profile") or subtype == "bot_message":
        return "bot"
    if message.get("user"):
        return "human"
    if subtype:
        return "system"
    return "unknown"


def normalize_thread(channel_name: str, channel_id: str, thread: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    root = thread.get("root", {})
    raw_messages = thread.get("messages") or [root]
    if root.get("ts") and all(item.get("ts") != root.get("ts") for item in raw_messages):
        raw_messages = [root] + raw_messages
    thread_ts = root.get("ts") or thread.get("thread_ts") or ""
    combined = "\n".join(message_text(item) for item in raw_messages)
    ticket_id = extract_ticket_id(combined)
    conversation_ticket_id = extract_conversation_ticket_id(combined)
    clickup_ticket_ids = extract_clickup_ticket_ids(combined)
    clickup_ticket_id = clickup_ticket_ids[0] if clickup_ticket_ids else extract_clickup_id(combined)
    if not clickup_ticket_id and ticket_id and not ticket_id.casefold().startswith("tkt-"):
        # Escalation and closed-ticket Slack messages often contain the
        # ClickUp task ID as plain text rather than as a ClickUp URL.
        clickup_ticket_id = ticket_id
        clickup_ticket_ids = [ticket_id]
    conversation_id = conversation_ticket_id or clickup_ticket_id or ticket_id or f"slack:{channel_id}:{thread_ts}"
    normalized_messages = []
    for index, message in enumerate(raw_messages):
        normalized_messages.append({
            "message_id": message.get("ts") or f"{conversation_id}:{index}",
            "conversation_id": conversation_id,
            "channel_name": channel_name,
            "channel_id": channel_id,
            "thread_ts": thread_ts,
            "sender_id": message.get("user") or message.get("bot_id"),
            "sender_role": classify_sender(message),
            "message_text": message_text(message),
            "timestamp": iso_ts(message.get("ts")),
            "is_root_message": message.get("ts") == thread_ts,
        })
    combined = "\n".join(item["message_text"] for item in normalized_messages)
    timestamps = [parse_ts(item["timestamp"]) for item in normalized_messages if item["timestamp"]]
    roles = Counter(item["sender_role"] for item in normalized_messages)
    conversation = {
        "conversation_id": conversation_id,
        "ticket_id": ticket_id,
        "conversation_ticket_id": conversation_ticket_id,
        "clickup_ticket_id": clickup_ticket_id,
        "clickup_ticket_ids": clickup_ticket_ids,
        "channel_name": channel_name,
        "channel_id": channel_id,
        "thread_ts": thread_ts,
        "customer_id": extract_field(combined, "customer_id"),
        "customer_name": extract_field(combined, "customer_name"),
        "customer_number": extract_field(combined, "customer_number"),
        "phone_number": extract_field(combined, "phone_number") or extract_phone_number(combined),
        "email": extract_field(combined, "email"),
        "account_number": extract_field(combined, "account_number"),
        "platform": extract_field(combined, "platform"),
        "intent": extract_field(combined, "intent"),
        "priority": extract_field(combined, "priority"),
        "assigned_to": extract_field(combined, "assigned_to"),
        "resolution_status": extract_field(combined, "resolution_status"),
        "closed_by": extract_field(combined, "closed_by"),
        "started_at": min(timestamps).isoformat() if timestamps else None,
        "last_message_at": max(timestamps).isoformat() if timestamps else None,
        "message_count": len(normalized_messages),
        "human_message_count": roles.get("human", 0),
        "bot_message_count": roles.get("bot", 0),
        "unknown_message_count": roles.get("unknown", 0),
        "escalated": channel_name == "escalations" or bool(re.search(r"\bescalat(?:e|ed|ion)\b|handover", combined, re.I)),
        "closed": channel_name == "closed_tickets" or bool(re.search(r"\bclosed\b|\bresolved\b", combined, re.I)),
        "raw_message_count": len(raw_messages),
    }
    return conversation, normalized_messages


def customer_key(record: dict[str, Any]) -> str | None:
    for field in ("customer_id", "customer_number", "account_number", "phone_number", "email", "customer_name"):
        value = record.get(field)
        if value:
            return f"{field}:{' '.join(str(value).casefold().split())}"
    return None


def match_lifecycle(conversations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in conversations:
        key = record.get("clickup_ticket_id") or record.get("ticket_id") or record.get("conversation_id") or customer_key(record) or record.get("thread_ts")
        grouped.setdefault(str(key).casefold(), []).append(record)
    matches = []
    for key, records in grouped.items():
        names = {record["channel_name"] for record in records}
        matches.append({
            "match_key": key,
            "bot_conversation_id": next((r["conversation_id"] for r in records if r["channel_name"] == "bot_conversations"), None),
            "escalation_conversation_id": next((r["conversation_id"] for r in records if r["channel_name"] == "escalations"), None),
            "closed_conversation_id": next((r["conversation_id"] for r in records if r["channel_name"] == "closed_tickets"), None),
            "source_channels": ";".join(sorted(names)),
            "lifecycle_state": "bot_only" if names == {"bot_conversations"} else "escalated_and_closed" if {"escalations", "closed_tickets"}.issubset(names) else "escalated" if "escalations" in names else "closed" if "closed_tickets" in names else "unknown",
            "record_count": len(records),
            "ambiguous": len(records) > 1 and len({r["conversation_id"] for r in records}) > 1 and not ("bot_conversations" in names or "escalations" in names or "closed_tickets" in names),
        })
    return matches


def quality_report(records: list[dict[str, Any]], matches: list[dict[str, Any]], channel_counts: dict[str, int]) -> list[dict[str, Any]]:
    total = len(records)
    checks = [
        ("bot_conversation_records", channel_counts.get("bot_conversations", 0), channel_counts.get("bot_conversations", 0)),
        ("escalation_records", channel_counts.get("escalations", 0), channel_counts.get("escalations", 0)),
        ("closed_ticket_records", channel_counts.get("closed_tickets", 0), channel_counts.get("closed_tickets", 0)),
        ("records_with_customer_identifier", sum(bool(customer_key(r)) for r in records), total),
        ("records_with_intent", sum(bool(r.get("intent")) for r in records), total),
        ("records_with_ticket_or_conversation_id", sum(bool(r.get("conversation_id")) for r in records), total),
        ("records_with_timestamps", sum(bool(r.get("started_at")) for r in records), total),
        ("lifecycle_groups", len(matches), len(matches)),
        ("groups_with_multiple_lifecycle_stages", sum(m["source_channels"].count(";") > 0 for m in matches), len(matches)),
        ("groups_with_ambiguous_matches", sum(bool(m["ambiguous"]) for m in matches), len(matches)),
    ]
    return [{"check": name, "present": present, "total": denominator, "coverage_pct": round(present / denominator * 100, 2) if denominator else 0.0} for name, present, denominator in checks]


def metric_readiness(records: list[dict[str, Any]], matches: list[dict[str, Any]]) -> list[dict[str, str]]:
    customer_ready = any(customer_key(r) for r in records)
    intent_ready = any(r.get("intent") for r in records)
    lifecycle_ready = any(";" in m["source_channels"] for m in matches)
    return [
        {"metric": "Total conversations", "status": "ready", "reason": "Conversation records are created from Slack threads"},
        {"metric": "Unique customers", "status": "ready" if customer_ready else "not_ready", "reason": "Requires at least one reliable customer identifier"},
        {"metric": "Total messages", "status": "ready", "reason": "Messages are normalized separately from conversations"},
        {"metric": "Daily trends", "status": "ready", "reason": "Slack timestamps are preserved"},
        {"metric": "Distribution by channel", "status": "ready", "reason": "Source Slack channel is preserved"},
        {"metric": "Escalation rate", "status": "partial" if lifecycle_ready else "not_ready", "reason": "Requires reliable cross-channel lifecycle matching"},
        {"metric": "Escalation by intent", "status": "partial" if lifecycle_ready and intent_ready else "not_ready", "reason": "Requires lifecycle matches and intent fields"},
        {"metric": "Bot-only completion rate", "status": "partial" if lifecycle_ready else "not_ready", "reason": "Requires complete bot and escalation populations"},
        {"metric": "Bot resolution rate", "status": "partial" if lifecycle_ready else "not_ready", "reason": "Requires reliable closure evidence"},
    ]


def load_fixture_channel(path: Path, name: str) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    payload = json.loads((path / f"{name}.json").read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        return payload.get("channel_id", name), payload.get("roots", []), payload.get("threads", [])
    return name, payload, []


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixture-dir", type=Path)
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--output-dir", type=Path, default=Path("output/slack"))
    return parser


def get_slack_token() -> tuple[str, str]:
    admin_token = os.getenv("SLACK_ADMIN_USER_TOKEN")
    if admin_token:
        return admin_token, "SLACK_ADMIN_USER_TOKEN"
    bot_token = os.getenv("SLACK_BOT_TOKEN")
    if bot_token:
        return bot_token, "SLACK_BOT_TOKEN"
    raise SystemExit("Set SLACK_ADMIN_USER_TOKEN or SLACK_BOT_TOKEN in .env")


def main() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    load_dotenv()
    output = args.output_dir
    client = None
    channel_config: dict[str, str] = {}
    if args.live:
        token, token_name = get_slack_token()
        LOG.info("Using Slack credential from %s", token_name)
        channel_config = {name: os.getenv(f"SLACK_{name.upper()}_CHANNEL_ID", "") for name in CHANNEL_NAMES}
        missing = [name for name, channel_id in channel_config.items() if not channel_id]
        if missing:
            raise SystemExit(f"Missing Slack channel IDs: {', '.join(missing)}")
        client = WebClient(token=token)
    all_conversations: list[dict[str, Any]] = []
    all_messages: list[dict[str, Any]] = []
    channel_counts: dict[str, int] = {}
    oldest = datetime.now(timezone.utc) - timedelta(days=args.days)
    for channel_name in CHANNEL_NAMES:
        fixture_threads = None
        if args.fixture_dir:
            channel_id, roots, fixture_threads = load_fixture_channel(args.fixture_dir, channel_name)
        else:
            channel_id = channel_config[channel_name]
            info = retry_call(client.conversations_info, channel=channel_id)
            LOG.info("Reading Slack channel %s", info.get("channel", {}).get("name", channel_id))
            roots = fetch_history(client, channel_id, oldest, args.limit)
        roots = [root for root in roots if is_content_root(root)]
        threads = reconstruct_threads(client, channel_id, roots[:args.limit], fixture_threads)
        channel_conversations = []
        for thread in threads:
            conversation, messages = normalize_thread(channel_name, channel_id, thread)
            channel_conversations.append(conversation)
            all_conversations.append(conversation)
            all_messages.extend(messages)
        channel_counts[channel_name] = len(channel_conversations)
        write_json(output / "raw" / f"{channel_name}.json", {"channel_id": channel_id, "threads": threads})
    # Processed data is deduplicated by message ID and channel/conversation key.
    unique_messages = {f"{item['channel_id']}:{item['message_id']}": item for item in all_messages}
    unique_conversations = {}
    for item in all_conversations:
        key = f"{item['channel_name']}:{item['conversation_id']}".casefold()
        unique_conversations.setdefault(key, item)
    all_messages = list(unique_messages.values())
    all_conversations = list(unique_conversations.values())
    matches = match_lifecycle(all_conversations)
    quality = quality_report(all_conversations, matches, channel_counts)
    readiness = metric_readiness(all_conversations, matches)
    conversation_fields = list(all_conversations[0]) if all_conversations else ["conversation_id"]
    message_fields = list(all_messages[0]) if all_messages else ["message_id"]
    match_fields = list(matches[0]) if matches else ["match_key"]
    write_csv(output / "processed" / "conversations.csv", all_conversations, conversation_fields)
    write_csv(output / "processed" / "messages.csv", all_messages, message_fields)
    write_csv(output / "processed" / "lifecycle_matches.csv", matches, match_fields)
    write_csv(output / "reports" / "data_quality_report.csv", quality, ["check", "present", "total", "coverage_pct"])
    write_csv(output / "reports" / "metric_readiness_report.csv", readiness, ["metric", "status", "reason"])
    write_json(output / "reports" / "extraction_summary.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date_range_days": args.days,
        "requested_limit_per_channel": args.limit,
        "channel_counts": channel_counts,
        "conversation_count_after_deduplication": len(all_conversations),
        "message_count_after_deduplication": len(all_messages),
        "lifecycle_group_count": len(matches),
        "quality_checks": quality,
        "metric_readiness": readiness,
    })
    LOG.info("Completed Slack discovery: %d conversations, %d messages, %d lifecycle groups", len(all_conversations), len(all_messages), len(matches))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
