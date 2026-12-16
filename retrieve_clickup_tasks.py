"""Read-only ClickUp discovery and Slack-enrichment script.

Live usage:
    python retrieve_clickup_tasks.py --live --days 7 --limit 50
    python retrieve_clickup_tasks.py --from-slack --limit 50

Safe local test:
    python retrieve_clickup_tasks.py --fixture-dir fixtures/clickup

Required live environment variables:
    CLICKUP_TOKEN
    CLICKUP_LIST_ID

Optional:
    SLACK_OUTPUT_DIR (defaults to output/slack)
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


LOG = logging.getLogger("clickup_discovery")
BASE_URL = "https://api.clickup.com/api/v2"


def parse_date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        text = str(value)
        if text.isdigit():
            return datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc).isoformat()
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({field: row.get(field) for field in fields} for row in rows)


def flatten_value(value: Any) -> str:
    if isinstance(value, dict):
        return " ".join(flatten_value(item) for item in value.values())
    if isinstance(value, list):
        return " ".join(flatten_value(item) for item in value)
    return str(value) if value is not None else ""


def field_value(custom_fields: list[dict[str, Any]], names: tuple[str, ...]) -> str | None:
    for field in custom_fields:
        name = str(field.get("name", "")).casefold()
        if any(target in name for target in names):
            value = flatten_value(field.get("value"))
            if value:
                return value
    return None


def find_value(text: str, patterns: tuple[str, ...]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.M)
        if match:
            return match.group(1).strip().strip("*_`")
    return None


def extract_ticket_data(task: dict[str, Any], comments: list[dict[str, Any]]) -> dict[str, Any]:
    custom_fields = task.get("custom_fields") or []
    status = task.get("status") or {}
    assignees = task.get("assignees") or []
    text = "\n".join([
        str(task.get("name") or ""),
        str(task.get("description") or ""),
        "\n".join(str(comment.get("comment_text") or comment.get("comment") or "") for comment in comments),
    ])
    task_id = str(task.get("id") or "")
    return {
        "ticket_id": task_id,
        "task_name": task.get("name"),
        "description": task.get("description"),
        "status": status.get("status"),
        "status_type": status.get("type"),
        "priority": (task.get("priority") or {}).get("priority"),
        "assignees": ";".join(str(person.get("username") or person.get("email") or person.get("id")) for person in assignees),
        "tags": ";".join(str(tag.get("name")) for tag in task.get("tags", [])),
        "created_at": parse_date(task.get("date_created")),
        "updated_at": parse_date(task.get("date_updated")),
        "due_at": parse_date(task.get("due_date")),
        "closed_at": parse_date(task.get("date_closed")),
        "url": task.get("url"),
        "customer_id": field_value(custom_fields, ("customer id", "customer_id")) or find_value(text, (r"customer[_ ]?id\s*[:=]\s*([^\n]+)",)),
        "customer_name": field_value(custom_fields, ("customer",)) or find_value(text, (r"customer\s*[:=]\s*([^\n]+)",)),
        "phone_number": field_value(custom_fields, ("phone", "mobile")) or find_value(text, (r"(?:phone|mobile|customer number)\s*[:=]\s*([^\n]+)", r"(?<!\w)(\+\d[\d\s().-]{7,}\d)")),
        "email": field_value(custom_fields, ("email",)) or find_value(text, (r"email\s*[:=]\s*([^\n]+)",)),
        "account_number": field_value(custom_fields, ("account",)) or find_value(text, (r"account[_ ]?number\s*[:=]\s*([^\n]+)",)),
        "intent": field_value(custom_fields, ("intent",)) or find_value(text, (r"intent\s*[:=]\s*([^\n]+)",)),
        "platform": field_value(custom_fields, ("platform", "channel")) or find_value(text, (r"(?:platform|channel)\s*[:=]\s*([^\n]+)",)),
        "resolution_status": field_value(custom_fields, ("resolution",)) or find_value(text, (r"resolution(?:\s|_)*status\s*[:=]\s*([^\n]+)",)),
        "conversation_ticket_id": next(iter(dict.fromkeys(re.findall(r"\bTKT-[A-Za-z0-9_-]+\b", text, re.I))), None),
        # BOT_LABELS_JSON stores the Slack event that created the ClickUp task.
        # Keep these identifiers separate from the ClickUp task ID because a
        # live-conversation task and a customer-complaint task are different
        # records in the current workflow.
        "slack_ts": find_value(text, (r"\bslack[_ ]?ts\s*[:=]\s*([\d.]+)",)),
        "slack_channel_id": find_value(text, (r"\bslack[_ ]?channel\s*[:=]\s*([A-Z0-9]+)",)),
        "slack_thread_ts": find_value(text, (r"slack[_ ]?thread[_ ]?ts\s*[:=]\s*([\d.]+)",)),
        "comment_count": len(comments),
        "custom_field_count": len(custom_fields),
    }


def normalize_comment(task_id: str, comment: dict[str, Any]) -> dict[str, Any]:
    user = comment.get("user") or {}
    return {
        "comment_id": comment.get("id"),
        "ticket_id": task_id,
        "author": user.get("username") or user.get("email") or user.get("id"),
        "comment_text": comment.get("comment_text") or comment.get("comment"),
        "created_at": parse_date(comment.get("date")),
        "resolved": comment.get("resolved"),
    }


class ClickUpClient:
    def __init__(self, token: str):
        self.session = requests.Session()
        self.session.headers.update({"Authorization": token, "Content-Type": "application/json"})

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.session.get(f"{BASE_URL}{path}", params=params or {}, timeout=30)
        if not response.ok:
            detail = response.text[:500]
            raise RuntimeError(f"ClickUp request failed ({response.status_code}) for {path}: {detail}")
        return response.json()

    def list_tasks(self, list_id: str, days: int, limit: int) -> list[dict[str, Any]]:
        tasks: list[dict[str, Any]] = []
        page = 0
        params: dict[str, Any] = {"page": page, "include_closed": "true", "subtasks": "true", "include_timl": "true"}
        if days > 0:
            params["date_updated_gt"] = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
        while len(tasks) < limit:
            params["page"] = page
            payload = self.get(f"/list/{list_id}/task", params)
            tasks.extend(payload.get("tasks", []))
            if payload.get("last_page", True):
                break
            page += 1
        return tasks[:limit]

    def task_details(self, task_id: str) -> dict[str, Any]:
        return self.get(f"/task/{task_id}", {"custom_task_ids": "true", "include_subtasks": "true"})

    def task_comments(self, task_id: str) -> list[dict[str, Any]]:
        return self.get(f"/task/{task_id}/comment").get("comments", [])


def load_fixture(path: Path) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    tasks_payload = json.loads((path / "tasks.json").read_text(encoding="utf-8"))
    comments_path = path / "comments.json"
    comments_payload = json.loads(comments_path.read_text(encoding="utf-8")) if comments_path.exists() else {}
    tasks = tasks_payload.get("tasks", tasks_payload) if isinstance(tasks_payload, (dict, list)) else []
    comments = comments_payload.get("comments", comments_payload) if isinstance(comments_payload, dict) else {}
    return tasks, comments


def load_slack_rows(path: Path) -> list[dict[str, str]]:
    conversations = path / "processed" / "conversations.csv"
    if not conversations.exists():
        return []
    with conversations.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def slack_clickup_ids(path: Path, limit: int) -> list[str]:
    rows = load_slack_rows(path)
    values: set[str] = set()
    for row in rows:
        raw_values = row.get("clickup_ticket_ids") or []
        if isinstance(raw_values, str):
            raw_values = [raw_values]
        for value in list(raw_values) + [row.get("clickup_ticket_id"), row.get("ticket_id")]:
            candidate = str(value or "").strip()
            if candidate and not candidate.casefold().startswith(("tkt-", "slack:")):
                values.add(candidate)
    ids = sorted(values)
    return [task_id for task_id in ids if task_id][:limit]


def task_keys(ticket: dict[str, Any]) -> set[str]:
    keys = {str(ticket.get("ticket_id") or "").casefold()}
    url = str(ticket.get("url") or "")
    match = re.search(r"https?://(?:app\.)?clickup\.com/t/([A-Za-z0-9_-]+)", url, re.I)
    if match:
        keys.add(match.group(1).casefold())
    return {key for key in keys if key}


def match_slack(tickets: list[dict[str, Any]], slack_rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    matches = []
    for ticket in tickets:
        keys = task_keys(ticket)
        related = []
        for row in slack_rows:
            row_keys = {str(row.get(field) or "").casefold() for field in ("clickup_ticket_id", "ticket_id", "conversation_id")}
            if keys.intersection(row_keys - {""}):
                related.append(row)
        matches.append({
            "ticket_id": ticket.get("ticket_id"),
            "slack_match_count": len(related),
            "slack_conversation_ids": ";".join(sorted({row.get("conversation_id", "") for row in related})),
            "slack_source_channels": ";".join(sorted({row.get("channel_name", "") for row in related})),
            "match_status": "matched" if related else "unmatched",
        })
    return matches


def quality_report(tickets: list[dict[str, Any]], comments: list[dict[str, Any]], matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    total = len(tickets)
    checks = [
        ("tasks_retrieved", total, total),
        ("tasks_with_descriptions", sum(bool(t.get("description")) for t in tickets), total),
        ("tasks_with_status", sum(bool(t.get("status")) for t in tickets), total),
        ("tasks_with_assignees", sum(bool(t.get("assignees")) for t in tickets), total),
        ("tasks_with_creation_dates", sum(bool(t.get("created_at")) for t in tickets), total),
        ("tasks_with_closure_dates", sum(bool(t.get("closed_at")) for t in tickets), total),
        ("tasks_with_customer_identifiers", sum(bool(t.get("customer_id") or t.get("phone_number") or t.get("email")) for t in tickets), total),
        ("tasks_with_intents", sum(bool(t.get("intent")) for t in tickets), total),
        ("tasks_with_comments", sum((t.get("comment_count") or 0) > 0 for t in tickets), total),
        ("tasks_matched_to_slack", sum(m.get("match_status") == "matched" for m in matches), total),
        ("comments_retrieved", len(comments), len(comments)),
    ]
    return [{"check": name, "present": present, "total": denominator, "coverage_pct": round(present / denominator * 100, 2) if denominator else 0.0} for name, present, denominator in checks]


def metric_readiness(tickets: list[dict[str, Any]], matches: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {"metric": "Escalation rate", "status": "partial" if tickets else "not_ready", "reason": "ClickUp provides ticket population; Slack is needed for the denominator"},
        {"metric": "Escalation by intent", "status": "ready" if any(t.get("intent") for t in tickets) else "not_ready", "reason": "Requires intent in task fields, descriptions, comments, or Slack"},
        {"metric": "Bot-only completion rate", "status": "partial" if any(m.get("match_status") == "matched" for m in matches) else "not_ready", "reason": "Requires Slack bot conversations that do not have a ClickUp escalation task"},
        {"metric": "Bot resolution rate", "status": "partial" if any(t.get("closed_at") or t.get("resolution_status") for t in tickets) else "not_ready", "reason": "Requires reliable closure or resolution evidence"},
        {"metric": "Human resolution time", "status": "ready" if any(t.get("created_at") and t.get("closed_at") for t in tickets) else "not_ready", "reason": "Requires task creation and closure timestamps"},
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixture-dir", type=Path)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--from-slack", action="store_true", help="Retrieve only ClickUp task IDs found in Slack output")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--output-dir", type=Path, default=Path("output/clickup"))
    parser.add_argument("--slack-output-dir", type=Path, default=Path(os.getenv("SLACK_OUTPUT_DIR", "output/slack")))
    return parser


def main() -> int:
    load_dotenv()
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raw_tasks: list[dict[str, Any]]
    comments_by_task: dict[str, list[dict[str, Any]]]
    list_id = os.getenv("CLICKUP_LIST_ID", "fixture")
    if args.fixture_dir:
        raw_tasks, comments_by_task = load_fixture(args.fixture_dir)
        raw_tasks = raw_tasks[:args.limit]
    elif args.from_slack:
        token = os.getenv("CLICKUP_API_TOKEN") or os.getenv("CLICKUP_TOKEN")
        if not token:
            raise SystemExit("CLICKUP_API_TOKEN or CLICKUP_TOKEN is required for --from-slack")
        client = ClickUpClient(token)
        requested_ids = slack_clickup_ids(args.slack_output_dir, args.limit)
        if not requested_ids:
            raise SystemExit("No clickup_ticket_id values found in the Slack processed output")
        list_id = "from-slack"
        raw_tasks = []
        comments_by_task = {}
        for index, task_id in enumerate(requested_ids, start=1):
            try:
                raw_tasks.append(client.task_details(task_id))
                comments_by_task[task_id] = client.task_comments(task_id)
                LOG.info("Read ClickUp task %d/%d from Slack ID: %s", index, len(requested_ids), task_id)
            except RuntimeError as error:
                LOG.warning("Could not retrieve Slack-linked ClickUp task %s: %s", task_id, error)
    else:
        token = os.getenv("CLICKUP_API_TOKEN") or os.getenv("CLICKUP_TOKEN")
        list_id = os.getenv("CLICKUP_LIST_ID")
        if not token or not list_id:
            raise SystemExit("CLICKUP_API_TOKEN or CLICKUP_TOKEN, and CLICKUP_LIST_ID, are required for --live")
        client = ClickUpClient(token)
        raw_tasks = client.list_tasks(list_id, args.days, args.limit)
        comments_by_task = {}
        detailed_tasks = []
        for index, task in enumerate(raw_tasks, start=1):
            task_id = str(task.get("id"))
            try:
                detailed_tasks.append(client.task_details(task_id))
                comments_by_task[task_id] = client.task_comments(task_id)
            except RuntimeError as error:
                LOG.warning("Could not retrieve details/comments for task %s: %s", task_id, error)
                detailed_tasks.append(task)
                comments_by_task[task_id] = []
            LOG.info("Read ClickUp task %d/%d: %s", index, len(raw_tasks), task_id)
        raw_tasks = detailed_tasks
    all_comments = []
    tickets = []
    for task in raw_tasks:
        task_id = str(task.get("id") or "")
        task_comments = comments_by_task.get(task_id, [])
        tickets.append(extract_ticket_data(task, task_comments))
        all_comments.extend(normalize_comment(task_id, comment) for comment in task_comments)
    slack_rows = load_slack_rows(args.slack_output_dir)
    matches = match_slack(tickets, slack_rows)
    quality = quality_report(tickets, all_comments, matches)
    readiness = metric_readiness(tickets, matches)
    output = args.output_dir
    write_json(output / "raw" / "tasks.json", {"list_id": list_id, "tasks": raw_tasks})
    write_json(output / "raw" / "comments.json", comments_by_task)
    ticket_fields = list(tickets[0]) if tickets else ["ticket_id"]
    comment_fields = list(all_comments[0]) if all_comments else ["comment_id"]
    match_fields = list(matches[0]) if matches else ["ticket_id"]
    write_csv(output / "processed" / "tickets.csv", tickets, ticket_fields)
    write_csv(output / "processed" / "comments.csv", all_comments, comment_fields)
    write_csv(output / "processed" / "slack_clickup_matches.csv", matches, match_fields)
    write_csv(output / "reports" / "data_quality_report.csv", quality, ["check", "present", "total", "coverage_pct"])
    write_csv(output / "reports" / "metric_readiness_report.csv", readiness, ["metric", "status", "reason"])
    write_json(output / "reports" / "extraction_summary.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "list_id": list_id,
        "date_range_days": args.days,
        "requested_limit": args.limit,
        "task_count": len(tickets),
        "comment_count": len(all_comments),
        "slack_rows_available": len(slack_rows),
        "matched_task_count": sum(match["match_status"] == "matched" for match in matches),
        "quality_checks": quality,
        "metric_readiness": readiness,
    })
    LOG.info("Completed ClickUp discovery: %d tasks, %d comments, %d Slack matches", len(tickets), len(all_comments), sum(match["match_status"] == "matched" for match in matches))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
