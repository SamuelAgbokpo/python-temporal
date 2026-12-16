"""Employee onboarding workflow"""

import asyncio
import logging
from datetime import timedelta
from typing import List

from temporalio import workflow
from temporalio.common import RetryPolicy

from app.models.payloads import OnboardingInput, OnboardingResult
from app.config.settings import get_config, SlackConfig, GitHubConfig, ZohoConfig, VPNConfig, ClickUpConfig
from app.activities.slack_activity import invite_slack_user, post_onboarding_report
from app.activities.github_activity import github_add_user, github_assign_teams
from app.activities.zoho_activity import create_zoho_mailbox
from app.activities.vpn_activity import vpn_create_account
from app.activities.clickup_activity import clickup_add_comment, clickup_update_status

logger = logging.getLogger(__name__)


@workflow.defn
class EmployeeOnboardingWorkflow:
    """
    Employee Onboarding Workflow
    
    Orchestrates the complete onboarding process:
    1. Validates employee data
    2. Executes parallel provisioning (Slack, GitHub, Zoho, VPN)
    3. Posts summary to Slack
    4. Updates ClickUp task
    
    Workflow is replay-safe and uses idempotent activities.
    """

    @workflow.run
    async def run(self, input_data: OnboardingInput) -> OnboardingResult:
        """
        Main workflow execution
        
        Args:
            input_data: Onboarding request with employee details
            
        Returns:
            OnboardingResult with completion status
        """
        logger.info(f"Starting onboarding workflow for {input_data.employee_name}")
        
        # Get configuration
        config = get_config()
        
        # Step 1: Validate request
        if not input_data.employee_name or not input_data.work_email or not input_data.role:
            logger.error(f"Invalid onboarding input: missing required fields")
            return OnboardingResult(
                success=False,
                employee_name=input_data.employee_name,
                work_email=input_data.work_email,
                errors=["Missing required fields: employee_name, work_email, role"],
            )

        result = OnboardingResult(
            success=True,
            employee_name=input_data.employee_name,
            work_email=input_data.work_email,
        )

        try:
            # Step 2: Execute parallel activities with retry policy
            retry_policy = RetryPolicy(
                initial_interval=timedelta(seconds=1),
                backoff_coefficient=2.0,
                maximum_interval=timedelta(seconds=60),
                maximum_attempts=3,
            )

            # Run all provisioning activities in parallel
            slack_result, github_add_result, zoho_result, vpn_result = await asyncio.gather(
                # A: Slack invitation
                workflow.execute_activity(
                    invite_slack_user,
                    input_data.work_email,
                    config.slack,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                ),
                # B: GitHub org add
                workflow.execute_activity(
                    github_add_user,
                    input_data.github_username or "",
                    config.github,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                ) if input_data.github_username else None,
                # C: Zoho mailbox
                workflow.execute_activity(
                    create_zoho_mailbox,
                    input_data.employee_name,
                    input_data.work_email,
                    config.zoho,
                    start_to_close_timeout=timedelta(seconds=60),
                    retry_policy=retry_policy,
                ),
                # D: VPN account
                workflow.execute_activity(
                    vpn_create_account,
                    input_data.work_email,
                    input_data.employee_name,
                    config.vpn,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=retry_policy,
                ),
            )

            # Update result from parallel activities
            result.slack_created = slack_result and slack_result.success
            if slack_result and not slack_result.success:
                result.errors.append(f"Slack: {slack_result.error}")

            result.zoho_created = zoho_result and zoho_result.success
            if zoho_result and not zoho_result.success:
                result.errors.append(f"Zoho: {zoho_result.error}")

            result.vpn_created = vpn_result and vpn_result.success
            if vpn_result and not vpn_result.success:
                result.errors.append(f"VPN: {vpn_result.error}")

            # GitHub add user
            if github_add_result:
                result.github_added = github_add_result.success
                if not github_add_result.success:
                    result.errors.append(f"GitHub add: {github_add_result.error}")

                # Step E: GitHub team assignments
                if result.github_added and input_data.github_username:
                    github_teams_result = await workflow.execute_activity(
                        github_assign_teams,
                        input_data.github_username,
                        input_data.backend_team,
                        input_data.frontend_team,
                        input_data.devops_team,
                        config.github,
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=retry_policy,
                    )
                    result.github_teams_assigned = github_teams_result and github_teams_result.success
                    if github_teams_result and not github_teams_result.success:
                        result.errors.append(f"GitHub teams: {github_teams_result.error}")

            # Step 3: Post onboarding summary to Slack
            teams = []
            if input_data.backend_team:
                teams.append("Backend")
            if input_data.frontend_team:
                teams.append("Frontend")
            if input_data.devops_team:
                teams.append("DevOps")

            await workflow.execute_activity(
                post_onboarding_report,
                config.slack.notification_channel,
                input_data.employee_name,
                input_data.work_email,
                input_data.github_username or "N/A",
                teams,
                input_data.role,
                config.slack,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_policy,
            )

            # Step 4: Update ClickUp task
            comment = f"✅ Onboarding completed for {input_data.employee_name}\n\n"
            comment += f"Slack: {'✓' if result.slack_created else '✗'}\n"
            comment += f"Zoho: {'✓' if result.zoho_created else '✗'}\n"
            comment += f"GitHub: {'✓' if result.github_added else '✗'}\n"
            comment += f"GitHub Teams: {'✓' if result.github_teams_assigned else '✗'}\n"
            comment += f"VPN: {'✓' if result.vpn_created else '✗'}\n"
            
            if result.errors:
                comment += f"\nErrors:\n" + "\n".join([f"- {e}" for e in result.errors])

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

        logger.info(f"Onboarding workflow completed for {input_data.employee_name}: {result.success}")
        return result
