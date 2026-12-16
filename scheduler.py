import os
import logging
from datetime import timedelta

from temporalio.client import (
    Client,
    Schedule,
    ScheduleSpec,
    ScheduleActionStartWorkflow,
    ScheduleIntervalSpec,
    ScheduleCalendarSpec,
    ScheduleRange,
    ScheduleUpdate,
    ScheduleUpdateInput,
)
from temporalio.service import RPCError

# -----------------------------
# Logging
# -----------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scheduler")

TASK_QUEUE = os.getenv(
    "TEMPORAL_TASK_QUEUE",
    "main-task-queue",
)

# -----------------------------
# Workflow imports (ONLY scheduled workflows)
# -----------------------------
# from workflows.workflows import PowerTransactionWorkflow
from workflows.wallet_slack_workflow import WalletReversalSlackWorkflow
# from workflows.wallet_balance import ProviderBalanceAlertWorkflow
from workflows.acme_wallet_workflow import ACMEWalletBalanceWorkflow
from workflows.oneubank_wallet_workflow import OneUBankWalletBalanceWorkflow
from workflows.legacy_contoso_transaction_summary import (
    LegacyTransactionSummarySlackAlertWorkflow,
)
from workflows.monthly_funding_summary_workflow import MonthlyFundingSummaryWorkflow
from workflows.weekly_report_workflow import WeeklyReportWorkflow
from workflows.report_generation_workflow import ReportGenerationWorkflow
from workflows.operation_report_workflow import OperationReportWorkflow
from workflows.customer_support_report_workflow import CustomerSupportReportWorkflow
from workflows.account_report_workflow import AccountReportWorkflow
from workflows.growth_report_workflow import GrowthReportWorkflow
from workflows.md_daily_report_workflow import MDDailyReportWorkflow
from workflows.growth_report_workflow import GrowthReportWorkflow
# from workflows.recharge_reminder_workflow import RechargeReminderWorkflow

try:
    from workflows.imisi_training_data_extraction_workflow import (
        ImisiTrainingDataExtractionWorkflow,
    )
except ImportError:
    ImisiTrainingDataExtractionWorkflow = None

# from workflows.etl_pipeline_workflow import ETLPipelineWorkflow
from workflows.app_reviews_workflow import AppReviewsWorkflow
from workflows.chatbot_analytics_workflow import ChatbotAnalyticsWorkflow


# -----------------------------
# Ensure Schedule (Create or Update) - Interval based
# -----------------------------
async def ensure_schedule(
    client: Client,
    *,
    schedule_id: str,
    workflow,
    action_id: str,
    every_minutes: int | None = None,
    cron_expression: str | None = None,
    timezone_name: str | None = None,
    args: list | None = None,
):
    if every_minutes is None and cron_expression is None:
        raise ValueError("Either every_minutes or cron_expression must be provided")

    spec_kwargs: dict = {}

    if every_minutes is not None:
        spec_kwargs["intervals"] = [
            ScheduleIntervalSpec(
                every=timedelta(minutes=every_minutes)
            )
        ]

    if cron_expression is not None:
        spec_kwargs["cron_expressions"] = [cron_expression]

    if timezone_name:
        spec_kwargs["time_zone_name"] = timezone_name

    spec = ScheduleSpec(**spec_kwargs)
    task_queue = os.getenv("TEMPORAL_TASK_QUEUE", TASK_QUEUE)

    schedule = Schedule(
        action=ScheduleActionStartWorkflow(
            id=action_id,
            workflow=workflow,
            args=args or [],
            task_queue=task_queue,
        ),
        spec=spec,
    )

    handle = client.get_schedule_handle(schedule_id)

    try:
        await handle.describe()

        async def updater(input: ScheduleUpdateInput):
            return ScheduleUpdate(schedule=schedule)

        await handle.update(updater)
        logger.info("Schedule updated: %s", schedule_id)

    except RPCError:
        await client.create_schedule(schedule_id, schedule)
        logger.info("Schedule created: %s", schedule_id)


# -----------------------------
# Ensure Schedule (Create or Update) - Calendar based
# -----------------------------
async def ensure_calendar_schedule(
    client: Client,
    *,
    schedule_id: str,
    workflow,
    action_id: str,
    day_of_week: int,
    hour: int,
    minute: int = 0,
    time_zone_name: str = "Africa/Lagos",
    args: list | None = None,
):
    spec = ScheduleSpec(
        calendars=[
            ScheduleCalendarSpec(
                day_of_week=(ScheduleRange(day_of_week),),
                hour=(ScheduleRange(hour),),
                minute=(ScheduleRange(minute),),
            )
        ],
        time_zone_name=time_zone_name,
    )
    task_queue = os.getenv("TEMPORAL_TASK_QUEUE", TASK_QUEUE)

    schedule = Schedule(
        action=ScheduleActionStartWorkflow(
            id=action_id,
            workflow=workflow,
            args=args or [],
            task_queue=task_queue,
        ),
        spec=spec,
    )

    handle = client.get_schedule_handle(schedule_id)

    try:
        await handle.describe()

        async def updater(input: ScheduleUpdateInput):
            return ScheduleUpdate(schedule=schedule)

        await handle.update(updater)
        logger.info("Calendar schedule updated: %s", schedule_id)

    except RPCError:
        await client.create_schedule(schedule_id, schedule)
        logger.info("Calendar schedule created: %s", schedule_id)


# -----------------------------
# Bootstrap all schedules
# -----------------------------
async def bootstrap_schedules(client: Client):
    logger.info("Bootstrapping Temporal schedules...")

    # await ensure_schedule(
    #     client,
    #     schedule_id="power-token-check-schedule",
    #     workflow=PowerTransactionWorkflow,
    #     every_minutes=30,
    #     action_id="power-token-check",
    # )

    await ensure_schedule(
        client,
        schedule_id="wallet-slack-reversal-schedule",
        workflow=WalletReversalSlackWorkflow,
        every_minutes=30,
        action_id="wallet-slack-reversal",
    )

    # await ensure_schedule(
    #     client,
    #     schedule_id="provider-balance-alert-schedule",
    #     workflow=ProviderBalanceAlertWorkflow,
    #     every_minutes=10,
    #     action_id="provider-balance-alert",
    # )

    await ensure_schedule(
        client,
        schedule_id="acme-wallet-balance-schedule",
        workflow=ACMEWalletBalanceWorkflow,
        every_minutes=10,
        action_id="acme-wallet-balance",
    )

    await ensure_schedule(
        client,
        schedule_id="oneubank-wallet-balance-schedule",
        workflow=OneUBankWalletBalanceWorkflow,
        every_minutes=10,
        action_id="oneubank-wallet-balance",
    )

    await ensure_schedule(
        client,
        schedule_id="legacy-transaction-summary-alert-schedule",
        workflow=LegacyTransactionSummarySlackAlertWorkflow,
        every_minutes=30,
        action_id="legacy-transaction-summary",
    )

    await ensure_schedule(
        client,
        schedule_id="monthly-funding-summary-schedule",
        workflow=MonthlyFundingSummaryWorkflow,
        action_id="monthly-funding-summary",
        cron_expression="5 0 1 * *",
        timezone_name="Africa/Lagos",
    )

    await ensure_calendar_schedule(
        client,
        schedule_id="weekly-business-report-schedule",
        workflow=WeeklyReportWorkflow,
        action_id="weekly-business-report",
        day_of_week=6,
        hour=11,
        minute=55,
        time_zone_name="Africa/Lagos",
        args=["business_kpi_report"],
    )

    # Commented out Saturday run as requested
    # await ensure_calendar_schedule(
    #     client,
    #     schedule_id="weekly-reports-ppt-schedule",
    #     workflow=GrowthReportWorkflow,
    #     action_id="weekly-reports-ppt",
    #     day_of_week=6,
    #     hour=11,
    #     minute=55,
    #     time_zone_name="Africa/Lagos",
    # )

    await ensure_calendar_schedule(
        client,
        schedule_id="operations-report-ppt-schedule",
        workflow=OperationReportWorkflow,
        action_id="operations-report-ppt",
        day_of_week=6,
        hour=11,
        minute=55,
        time_zone_name="Africa/Lagos",
    )

    await ensure_calendar_schedule(
        client,
        schedule_id="customer-support-report-ppt-schedule",
        workflow=CustomerSupportReportWorkflow,
        action_id="customer-support-report-ppt",
        day_of_week=6,
        hour=11,
        minute=55,
        time_zone_name="Africa/Lagos",
    )

    await ensure_calendar_schedule(
        client,
        schedule_id="account-report-schedule",
        workflow=AccountReportWorkflow,
        action_id="account-report",
        day_of_week=5,
        hour=2,
        minute=0,
        time_zone_name="Africa/Lagos",
        args=["account_report"],
    )

    # Run the MD Daily Report every 24 hours.
    await ensure_schedule(
        client,
        schedule_id="md-daily-report-schedule",
        workflow=MDDailyReportWorkflow,
        action_id="md-daily-report",
        every_minutes=1440,
    )

    # Monday 3:00 AM Africa/Lagos time - Weekly Growth Report
    await ensure_calendar_schedule(
        client,
        schedule_id="weekly-growth-report-schedule",
        workflow=GrowthReportWorkflow,
        action_id="weekly-growth-report",
        day_of_week=1,
        hour=3,
        minute=0,
        time_zone_name="Africa/Lagos",
    )

    # Keep dev branch extraction schedule when the workflow is available.
    if ImisiTrainingDataExtractionWorkflow is not None:
        await ensure_calendar_schedule(
            client,
            schedule_id="imisi-training-data-extraction-schedule",
            workflow=ImisiTrainingDataExtractionWorkflow,
            action_id="imisi-training-data-extraction",
            day_of_week=1,
            hour=2,
            minute=0,
            time_zone_name="Africa/Lagos",
            args=[{"anonymize_pii": True}],
        )

    # await ensure_schedule(
    #     client,
    #     schedule_id="mongo-to-bq-etl-incremental-schedule",
    #     workflow=ETLPipelineWorkflow,
    #     every_minutes=15,
    #     action_id="mongo-to-bq-etl-incremental",
    #     args=["incremental", 28, 1000],
    # )

    # ── ADDED: Daily 9:00 AM Africa/Lagos — Recharge Reminder Notifications ───
    # Reads BigQuery scheduled_notifications WHERE predicted_recharge_date = TODAY
    # and status = 'pending', sends reminders in batches of 500, then stamps
    # each batch as 'sent'. Idempotent — already-sent rows are automatically
    # skipped via the status check so no customer receives a duplicate.
    # await ensure_schedule(
    #     client,
    #     schedule_id="recharge-reminder-daily-schedule",
    #     workflow=RechargeReminderWorkflow,
    #     action_id="recharge-reminder-daily",
    #     cron_expression="0 9 * * *",
    #     timezone_name="Africa/Lagos",
    # )

    await ensure_schedule(
        client,
        schedule_id="app-reviews-scraper-schedule",
        workflow=AppReviewsWorkflow,
        every_minutes=720,
        action_id="app-reviews-scraper",
    )


    analytics_timezone = os.getenv("CHATBOT_ANALYTICS_TIMEZONE", "Africa/Lagos")

    await ensure_schedule(
        client,
        schedule_id="chatbot-analytics-daily-schedule",
        workflow=ChatbotAnalyticsWorkflow,
        action_id="chatbot-analytics-daily",
        every_minutes=1440,
        args=[
            1,
            "daily",
            True,
            analytics_timezone,
        ],
    )

    await ensure_schedule(
        client,
        schedule_id="chatbot-analytics-weekly-schedule",
        workflow=ChatbotAnalyticsWorkflow,
        action_id="chatbot-analytics-weekly",
        every_minutes=10080,
        args=[
            7,
            "weekly",
            True,
            analytics_timezone,
        ],
    )
    logger.info("Schedule bootstrap complete")
