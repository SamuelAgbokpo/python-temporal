"""ClickUp webhook handler and FastAPI endpoint"""

import logging
import json
import hmac
import hashlib
from fastapi import FastAPI, Request, HTTPException
from temporalio.client import Client

from app.config.settings import get_config
from app.models.payloads import ClickUpTaskPayload, WorkflowType, OnboardingInput, OffboardingInput
from app.workflows.onboarding_workflow import EmployeeOnboardingWorkflow
from app.workflows.offboarding_workflow import EmployeeOffboardingWorkflow

logger = logging.getLogger(__name__)


class ClickUpWebhookHandler:
    """Handles ClickUp webhook events and triggers Temporal workflows"""

    def __init__(self, app: FastAPI, temporal_client: Client):
        self.app = app
        self.temporal_client = temporal_client
        self.config = get_config()
        self._setup_routes()

    def _setup_routes(self):
        """Register webhook route"""
        @self.app.post("/clickup/webhook")
        async def clickup_webhook(request: Request):
            """
            ClickUp webhook endpoint
            
            Receives ClickUp task events, validates webhook signature,
            determines workflow type, and starts appropriate Temporal workflow.
            """
            return await self._handle_webhook(request)

    async def _handle_webhook(self, request: Request) -> dict:
        """
        Handle incoming ClickUp webhook
        
        Args:
            request: FastAPI request object
            
        Returns:
            Response dictionary with status
            
        Raises:
            HTTPException: If validation fails
        """
        # Get raw body for signature verification
        raw_body = await request.body()
        
        # Verify webhook signature
        if not self._verify_signature(raw_body, request.headers.get("X-Signature", "")):
            logger.error("Invalid webhook signature")
            raise HTTPException(status_code=401, detail="Invalid signature")

        # Parse JSON payload
        try:
            payload = await request.json()
        except json.JSONDecodeError:
            logger.error("Invalid JSON payload")
            raise HTTPException(status_code=400, detail="Invalid JSON")

        # Extract and validate ClickUp task data
        task_payload = self._extract_task_payload(payload)
        if not task_payload:
            logger.warning("Could not extract task payload from webhook")
            raise HTTPException(status_code=400, detail="Invalid payload format")

        # Determine workflow type
        workflow_type = task_payload.get_workflow_type()
        if not workflow_type:
            logger.info(f"Webhook not applicable (list: {task_payload.list_name}, status: {task_payload.status})")
            return {"status": "ignored", "reason": "Task does not match workflow criteria"}

        # Start appropriate workflow
        try:
            if workflow_type == WorkflowType.ONBOARDING:
                return await self._trigger_onboarding(task_payload)
            elif workflow_type == WorkflowType.OFFBOARDING:
                return await self._trigger_offboarding(task_payload)
            else:
                logger.error(f"Unknown workflow type: {workflow_type}")
                raise HTTPException(status_code=400, detail="Unknown workflow type")
        except Exception as e:
            logger.error(f"Error triggering workflow: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Workflow error: {str(e)}")

    async def _trigger_onboarding(self, task_payload: ClickUpTaskPayload) -> dict:
        """
        Trigger onboarding workflow
        
        Args:
            task_payload: Parsed ClickUp task payload
            
        Returns:
            Response dictionary with workflow ID
        """
        # Validate required fields
        if not task_payload.is_valid_onboarding():
            raise ValueError("Missing required onboarding fields")

        # Create workflow input
        workflow_input = OnboardingInput(
            task_id=task_payload.task_id,
            employee_name=task_payload.employee_name,
            work_email=task_payload.work_email,
            role=task_payload.role,
            github_username=task_payload.github_username,
            backend_team=task_payload.backend_team,
            frontend_team=task_payload.frontend_team,
            devops_team=task_payload.devops_team,
        )

        # Start workflow
        workflow_id = f"onboarding-{task_payload.task_id}-{task_payload.work_email}"
        
        handle = await self.temporal_client.start_workflow(
            EmployeeOnboardingWorkflow.run,
            workflow_input,
            id=workflow_id,
            task_queue=self.config.temporal.task_queue,
        )

        logger.info(f"Started onboarding workflow: {workflow_id}")
        return {
            "status": "started",
            "workflow_id": workflow_id,
            "workflow_type": "onboarding",
            "employee": task_payload.employee_name,
        }

    async def _trigger_offboarding(self, task_payload: ClickUpTaskPayload) -> dict:
        """
        Trigger offboarding workflow
        
        Args:
            task_payload: Parsed ClickUp task payload
            
        Returns:
            Response dictionary with workflow ID
        """
        # Validate required fields
        if not task_payload.is_valid_offboarding():
            raise ValueError("Missing required offboarding fields")

        # Create workflow input
        workflow_input = OffboardingInput(
            task_id=task_payload.task_id,
            employee_name=task_payload.employee_name,
            work_email=task_payload.work_email,
            github_username=task_payload.github_username,
            end_date=task_payload.end_date,
        )

        # Start workflow
        workflow_id = f"offboarding-{task_payload.task_id}-{task_payload.work_email}"
        
        handle = await self.temporal_client.start_workflow(
            EmployeeOffboardingWorkflow.run,
            workflow_input,
            id=workflow_id,
            task_queue=self.config.temporal.task_queue,
        )

        logger.info(f"Started offboarding workflow: {workflow_id}")
        return {
            "status": "started",
            "workflow_id": workflow_id,
            "workflow_type": "offboarding",
            "employee": task_payload.employee_name,
        }

    def _verify_signature(self, raw_body: bytes, signature: str) -> bool:
        """
        Verify ClickUp webhook signature
        
        Args:
            raw_body: Raw request body
            signature: Signature from X-Signature header
            
        Returns:
            True if signature is valid, False otherwise
        """
        try:
            expected_signature = hmac.new(
                self.config.clickup.webhook_secret.encode(),
                raw_body,
                hashlib.sha256,
            ).hexdigest()
            
            return hmac.compare_digest(signature, expected_signature)
        except Exception as e:
            logger.error(f"Signature verification error: {str(e)}")
            return False

    def _extract_task_payload(self, webhook_payload: dict) -> ClickUpTaskPayload:
        """
        Extract relevant fields from ClickUp webhook payload
        
        Args:
            webhook_payload: Raw webhook payload from ClickUp
            
        Returns:
            ClickUpTaskPayload with extracted data
        """
        try:
            # ClickUp webhook structure
            event = webhook_payload.get("event", {})
            task = event.get("task", {})
            list_obj = event.get("list", {})
            
            # Extract custom fields
            custom_fields = {field["name"]: field.get("value") for field in task.get("custom_fields", [])}
            
            return ClickUpTaskPayload(
                task_id=task.get("id", ""),
                list_name=list_obj.get("name", ""),
                status=task.get("status", {}).get("status", ""),
                employee_name=custom_fields.get("Employee Name", "") or task.get("name", "").split("-")[0],
                work_email=custom_fields.get("Work Email", ""),
                role=custom_fields.get("Role", ""),
                github_username=custom_fields.get("GitHub Username", ""),
                backend_team=custom_fields.get("Backend Team", False),
                frontend_team=custom_fields.get("Frontend Team", False),
                devops_team=custom_fields.get("DevOps Team", False),
                end_date=custom_fields.get("End Date", ""),
                provision_access=custom_fields.get("Provision Access", False),
                checklist=task.get("checklist", {}),
            )
        except Exception as e:
            logger.error(f"Error extracting task payload: {str(e)}", exc_info=True)
            return None


def setup_webhook_handler(app: FastAPI, temporal_client: Client):
    """
    Initialize ClickUp webhook handler
    
    Args:
        app: FastAPI application
        temporal_client: Temporal client instance
    """
    handler = ClickUpWebhookHandler(app, temporal_client)
    logger.info("ClickUp webhook handler initialized")
    return handler
