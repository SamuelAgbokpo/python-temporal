"""Employee offboarding workflow"""

import asyncio
import logging
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from app.models.payloads import OffboardingInput, OffboardingResult
from app.config.settings import get_config
from app.activities.slack_activity import deactivate_slack_user, post_offboarding_report
from app.activities.github_activity import github_remove_user, github_remove_teams
from app.activities.zoho_activity import disable_zoho_mailbox
from app.activities.vpn_activity import vpn_disable_account
from app.activities.clickup_activity import clickup_add_comment, clickup_update_status

logger = logging.getLogger(__name__)


@workflow.defn
class EmployeeOffboardingWorkflow:
    """
    Employee Offboarding Workflow
    
    Orchestrates the complete offboarding process:
    1. Validates employee data
    2. Executes parallel deprovisioning (Slack, GitHub, Zoho, VPN)
    3. Posts summary to Slack
    4. Updates ClickUp task
    
    Workflow is replay-safe and uses idempotent activities.
    """

    @workflow.run
    async def run(self, input_data: OffboardingInput) -> OffboardingResult:
        """
        Main workflow execution
        
        Args:
            input_data: Offboarding request with employee details
            
        Returns:
            OffboardingResult with completion status
        """
        logger.info(f"Starting offboarding workflow for {input_data.employee_name}")
        
        # Get configuration
        config = get_config()
        
        # Step 1: Validate request
        if not input_data.employee_name or not input_data.work_email:
            logger.error(f"Invalid offboarding input: missing required fields")
            return OffboardingResult(
                success=False,
                employee_name=input_data.employee_name,
                work_email=input_data.work_email,
                errors=["Missing required fields: employee_name, work_email"],
            )

        result = OffboardingResult(
            success=True,
            employee_name=input_data.employee_name,
            work_email=input_data.work_email,
        )

        try:
            # Step 2: Execute parallel deprovisioning activities with retry policy
            retry_policy = RetryPolicy(
                initial_interval=timedelta(seconds=1),
                backoff_coefficient=2.0,
                maximum_interval=timedelta(seconds=60),
                maximum_attempts=3,
            )

            # Run all deprovisioning activities in parallel
            slack_result, github_remove_result, github_teams_result, zoho_result, vpn_result = await asyncio.gather(
                # A: Slack deactivation
                workflow.execute_activity(
                    deactivate_slack_user,
                    input_data.work_email,
                    config.slack,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                ),
                # B: GitHub org removal
                workflow.execute_activity(
                    github_remove_user,
                    input_data.github_username or "",
                    config.github,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                ) if input_data.github_username else None,
                # B2: GitHub team removal (run in parallel with org removal)
                workflow.execute_activity(
                    github_remove_teams,
                    input_data.github_username or "",
                    config.github,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                ) if input_data.github_username else None,
                # C: Zoho mailbox disable
                workflow.execute_activity(
                    disable_zoho_mailbox,
                    input_data.work_email,
                    config.zoho,
                    start_to_close_timeout=timedelta(seconds=60),
                    retry_policy=retry_policy,
                ),
                # D: VPN disable
                workflow.execute_activity(
                    vpn_disable_account,
                    input_data.work_email,
                    config.vpn,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                ),
            )

            # Update result from parallel activities
            result.slack_deactivated = slack_result and slack_result.success
            if slack_result and not slack_result.success:
                result.errors.append(f"Slack: {slack_result.error}")

            result.zoho_disabled = zoho_result and zoho_result.success
            if zoho_result and not zoho_result.success:
                result.errors.append(f"Zoho: {zoho_result.error}")

            result.vpn_disabled = vpn_result and vpn_result.success
            if vpn_result and not vpn_result.success:
                result.errors.append(f"VPN: {vpn_result.error}")

            # GitHub removal
            if github_remove_result:
                result.github_removed = github_remove_result.success
                if not github_remove_result.success:
                    result.errors.append(f"GitHub org removal: {github_remove_result.error}")

            if github_teams_result:
                if not github_teams_result.success:
                    result.errors.append(f"GitHub team removal: {github_teams_result.error}")

            # Step 3: Post offboarding summary to Slack
            await workflow.execute_activity(
                post_offboarding_report,
                config.slack.notification_channel,
                input_data.employee_name,
                input_data.work_email,
                input_data.github_username or "N/A",
                result.errors,
                config.slack,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )

            # Step 4: Update ClickUp task
            comment = f"✅ Offboarding completed for {input_data.employee_name}\n\n"
            comment += f"Slack: {'✓' if result.slack_deactivated else '✗'}\n"
            comment += f"GitHub: {'✓' if result.github_removed else '✗'}\n"
            comment += f"Zoho: {'✓' if result.zoho_disabled else '✗'}\n"
            comment += f"VPN: {'✓' if result.vpn_disabled else '✗'}\n"
            
            if result.errors:
                comment += f"\nIssues:\n" + "\n".join([f"- {e}" for e in result.errors])

            await workflow.execute_activity(
                clickup_add_comment,
                input_data.task_id,
                comment,
                config.clickup,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )

            # Mark task as completed if no errors
            if not result.errors:
                await workflow.execute_activity(
                    clickup_update_status,
                    input_data.task_id,
                    "completed",
                    config.clickup,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                )

        except Exception as e:
            logger.error(f"Workflow error for {input_data.employee_name}: {str(e)}", exc_info=True)
            result.success = False
            result.errors.append(f"Workflow error: {str(e)}")

        logger.info(f"Offboarding workflow completed for {input_data.employee_name}: {result.success}")
        return result
