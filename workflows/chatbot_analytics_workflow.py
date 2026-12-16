"""Temporal workflow for scheduled chatbot analytics reporting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy


EXTRACTION_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=10),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=2),
    maximum_attempts=3,
)

@workflow.defn(name="ChatbotAnalyticsWorkflow")
class ChatbotAnalyticsWorkflow:
    """Orchestrate one complete chatbot analytics run."""

    @staticmethod
    def _calendar_window(period: str, timezone_name: str, now: datetime) -> tuple[str, str]:
        """Return the previous completed daily or weekly calendar window."""
        # Temporal workflow sandbox objects cannot be passed to ZoneInfo's
        # astimezone conversion. Africa/Lagos is UTC+1 year-round, so use a
        # deterministic fixed offset for the supported reporting timezone.
        timezone_offsets = {
            "Africa/Lagos": timedelta(hours=1),
            "UTC": timedelta(0),
        }
        offset = timezone_offsets.get(timezone_name)
        if offset is None:
            raise ValueError(
                f"Unsupported chatbot analytics timezone '{timezone_name}'. "
                "Use Africa/Lagos or UTC."
            )
        local_timezone = timezone(offset)
        local_now = (now.replace(tzinfo=timezone.utc) + offset).replace(tzinfo=local_timezone)
        current_date = local_now.date()
        if period == "daily":
            period_end_date = current_date
            period_start_date = period_end_date - timedelta(days=1)
        elif period == "weekly":
            current_monday = current_date - timedelta(days=current_date.weekday())
            period_end_date = current_monday
            period_start_date = period_end_date - timedelta(days=7)
        else:
            return "", ""

        start = datetime.combine(period_start_date, datetime.min.time(), tzinfo=local_now.tzinfo)
        end = datetime.combine(period_end_date, datetime.min.time(), tzinfo=local_now.tzinfo)
        return start.isoformat(), end.isoformat()

    @workflow.run
    async def run(
        self,
        days: int = 7,
        report_period: str = "weekly",
        deliver_report: bool = True,
        timezone_name: str = "Africa/Lagos",
    ) -> dict[str, Any]:
        period_start, period_end = self._calendar_window(
            report_period,
            timezone_name,
            workflow.now(),
        )
        workflow.logger.info(
            "Starting chatbot analytics run: period=%s, start=%s, end=%s, days=%s",
            report_period,
            period_start or "rolling",
            period_end or "rolling",
            days,
        )

        analytics_result = await workflow.execute_activity(
            "calculate_chatbot_analytics",
            args=[days, report_period, period_start or None, period_end or None],
            start_to_close_timeout=timedelta(minutes=60),
            schedule_to_close_timeout=timedelta(minutes=60),
            retry_policy=EXTRACTION_RETRY_POLICY,
        )

        delivery_result = "skipped: delivery disabled"
        if deliver_report:
            delivery_result = await workflow.execute_activity(
                "send_chatbot_analytics_report",
                args=[analytics_result.get("metrics", {})],
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )

        metrics = analytics_result.get("metrics", {})
        workflow.logger.info(
            "Chatbot analytics completed: live=%s, escalated=%s, closed=%s",
            metrics.get("live_conversation_count"),
            metrics.get("escalated_live_conversation_count"),
            metrics.get("closed_record_count"),
        )

        return {
            "status": "success",
            "metrics": metrics,
            "delivery": delivery_result,
        }

