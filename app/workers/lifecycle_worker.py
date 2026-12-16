"""Temporal worker setup for Employee Lifecycle Automation"""

import logging
from concurrent.futures import ThreadPoolExecutor
from temporalio.worker import Worker
from temporalio.client import Client

# Workflows
from app.workflows.onboarding_workflow import EmployeeOnboardingWorkflow
from app.workflows.offboarding_workflow import EmployeeOffboardingWorkflow

# Activities
from app.activities.slack_activity import (
    invite_slack_user,
    deactivate_slack_user,
    post_onboarding_report,
    post_offboarding_report,
)
from app.activities.github_activity import (
    github_add_user,
    github_remove_user,
    github_assign_teams,
    github_remove_teams,
)
from app.activities.zoho_activity import (
    create_zoho_mailbox,
    disable_zoho_mailbox,
)
from app.activities.vpn_activity import (
    vpn_create_account,
    vpn_disable_account,
)
from app.activities.clickup_activity import (
    clickup_add_comment,
    clickup_update_checklist,
    clickup_update_status,
)

logger = logging.getLogger(__name__)


def create_lifecycle_worker(client: Client, task_queue: str = "lifecycle-task-queue") -> Worker:
    """
    Create Temporal worker for Employee Lifecycle Automation
    
    Args:
        client: Connected Temporal client
        task_queue: Task queue name
        
    Returns:
        Configured Worker instance
    """
    executor = ThreadPoolExecutor(max_workers=10)

    worker = Worker(
        client,
        task_queue=task_queue,
        workflows=[
            EmployeeOnboardingWorkflow,
            EmployeeOffboardingWorkflow,
        ],
        activities=[
            # Slack activities
            invite_slack_user,
            deactivate_slack_user,
            post_onboarding_report,
            post_offboarding_report,
            # GitHub activities
            github_add_user,
            github_remove_user,
            github_assign_teams,
            github_remove_teams,
            # Zoho activities
            create_zoho_mailbox,
            disable_zoho_mailbox,
            # VPN activities
            vpn_create_account,
            vpn_disable_account,
            # ClickUp activities
            clickup_add_comment,
            clickup_update_checklist,
            clickup_update_status,
        ],
    )

    logger.info(f"Lifecycle worker created for task queue: {task_queue}")
    return worker
