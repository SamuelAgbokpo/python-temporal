import logging
import logging
from concurrent.futures import ThreadPoolExecutor
from temporalio.worker import Worker

# -----------------------------
# Workflows
# -----------------------------
# from workflows.workflows import PowerTransactionWorkflow
from workflows.wallet_slack_workflow import WalletReversalSlackWorkflow
# from workflows.wallet_balance import (
#     ProviderBalanceAlertWorkflow,
#     ProviderBalanceMonitorWorkflow,
#     # ProviderBalanceAlertWorkflow,
#     # ProviderBalanceMonitorWorkflow,
# )
from workflows.acme_wallet_workflow import ACMEWalletBalanceWorkflow
from workflows.oneubank_wallet_workflow import OneUBankWalletBalanceWorkflow
from workflows.legacy_contoso_transaction_summary import (
    LegacyTransactionSummarySlackAlertWorkflow,
)
from workflows.monthly_funding_summary_workflow import MonthlyFundingSummaryWorkflow
from workflows.weekly_report_workflow import WeeklyReportWorkflow, MultiQueryWorkflow
from workflows.report_generation_workflow import ReportGenerationWorkflow
from workflows.operation_report_workflow import OperationReportWorkflow
from workflows.customer_support_report_workflow import CustomerSupportReportWorkflow
from workflows.account_report_workflow import AccountReportWorkflow
from workflows.growth_report_workflow import GrowthReportWorkflow
from workflows.md_daily_report_workflow import MDDailyReportWorkflow
from workflows.growth_report_workflow import GrowthReportWorkflow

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
# Activities
# -----------------------------
# from activities.wallet_balance import (
#     fetch_provider_balances,
#     check_balance_thresholds,
#     send_slack_alerts,
# )
from activities.wallet_slack_activities import (
    fetch_wallet_summary,
    send_wallet_summary_to_slack,
)
from activities.activities import check_prepaid_token
from activities.acme_wallet_balance import (
    fetch_acme_wallet_balance,
    check_acme_balance_threshold,
    send_acme_slack_alert,
)
from activities.oneubank_wallet_balance import (
    fetch_oneubank_wallet_balance,
    check_oneubank_balance_threshold,
    send_oneubank_slack_alert,
)
from activities.legacy_contoso_transaction_summary import (
    query_transaction_summary_and_alert,
)
from activities.monthly_funding_summary import (
    generate_monthly_funding_summary,
    send_monthly_funding_summary_email,
)
from activities.weekly_report_activities import (
    send_to_zoho_mail,
    get_date_range,
    execute_postgres_queries,
    execute_mongodb_queries,
    calculate_business_parameters,
)
from activities.weekly_report_presentation_activity import generate_kpi_presentation
from activities.report_generation_activity import generate_reports_ppt_activity
from activities.operation_report_activity import generate_operation_report_activity
from activities.customer_support_report_activity import (
    generate_customer_support_report_activity,
)
from activities.report_email_activity import send_generated_report_email
from activities.account_report_activities import (
    get_account_week_range,
    build_account_weekly_tables,
    build_account_daily_merchants_table,
    generate_account_report_presentation,
    send_account_report_email,
)
from activities.md_report_activities import (
    get_md_day_range,
    build_md_daily_metrics,
    send_md_slack_report,
)
from activities.growth_report_activities import (
    get_growth_week_range,
    build_growth_weekly_tables,
    generate_growth_presentation,
    send_growth_report_email,
)
from activities.imisi_training_data_extraction_activities import (
    fetch_distinct_senders,
    extract_training_data_batch,
    write_extraction_summary,
    upload_training_data_to_gcs,
)
from activities.etl_pipeline_activity import run_etl_activity
from activities.app_reviews_activities import fetch_and_post_new_reviews, get_monitored_apps
from activities.chatbot_analytics_activities import (
    calculate_chatbot_analytics,
    send_chatbot_analytics_report,
)

try:
    from activities.imisi_training_data_extraction_activities import (
        fetch_distinct_senders,
        extract_training_data_batch,
        write_extraction_summary,
        upload_training_data_to_gcs,
    )
except ImportError:
    fetch_distinct_senders = None
    extract_training_data_batch = None
    write_extraction_summary = None
    upload_training_data_to_gcs = None


# -----------------------------
# Logging
# -----------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("worker")


# -----------------------------
# Worker Factory
# -----------------------------
def create_worker(client, task_queue: str = "main-task-queue"):
    """Create a Temporal Worker for the given client and task queue.

    Does NOT run the worker — caller decides when to run.
    """
    executor = ThreadPoolExecutor(max_workers=20)

    workflow_defs = [
        # PowerTransactionWorkflow,
        WalletReversalSlackWorkflow,
        # ProviderBalanceAlertWorkflow,
        # ProviderBalanceMonitorWorkflow,
        ACMEWalletBalanceWorkflow,
        OneUBankWalletBalanceWorkflow,
        LegacyTransactionSummarySlackAlertWorkflow,
        MonthlyFundingSummaryWorkflow,
        WeeklyReportWorkflow,
        MultiQueryWorkflow,
        AccountReportWorkflow,
        ReportGenerationWorkflow,
        OperationReportWorkflow,
        MDDailyReportWorkflow,
        GrowthReportWorkflow,
        AppReviewsWorkflow,
        ChatbotAnalyticsWorkflow,
    ]

    if ImisiTrainingDataExtractionWorkflow is not None:
        workflow_defs.append(ImisiTrainingDataExtractionWorkflow)

    activity_defs = [
        fetch_and_post_new_reviews,
        get_monitored_apps,
        check_prepaid_token,
        fetch_wallet_summary,
        send_wallet_summary_to_slack,
        # fetch_provider_balances,
        # check_balance_thresholds,
        # send_slack_alerts,
        fetch_acme_wallet_balance,
        check_acme_balance_threshold,
        send_acme_slack_alert,
        fetch_oneubank_wallet_balance,
        check_oneubank_balance_threshold,
        send_oneubank_slack_alert,
        query_transaction_summary_and_alert,
        generate_monthly_funding_summary,
        send_monthly_funding_summary_email,
        send_to_zoho_mail,
        get_date_range,
        execute_postgres_queries,
        execute_mongodb_queries,
        calculate_business_parameters,
        generate_kpi_presentation,
        get_account_week_range,
        build_account_weekly_tables,
        build_account_daily_merchants_table,
        generate_account_report_presentation,
        send_account_report_email,
        generate_reports_ppt_activity,
        generate_operation_report_activity,
        get_md_day_range,
        build_md_daily_metrics,
        send_md_slack_report,
        get_growth_week_range,
        build_growth_weekly_tables,
        generate_growth_presentation,
        send_growth_report_email,
        calculate_chatbot_analytics,
        send_chatbot_analytics_report,
    ]

    imisi_activities = [
        fetch_distinct_senders,
        extract_training_data_batch,
        write_extraction_summary,
        upload_training_data_to_gcs,
    ]

    activity_defs.extend(
        [activity for activity in imisi_activities if activity is not None]
    )

    worker = Worker(
        client,
        task_queue=task_queue,
        workflows=workflow_defs,
        activities=activity_defs,
        activity_executor=executor,
    )

    logger.info("🚀 Worker created on task queue: %s", task_queue)
    return worker
