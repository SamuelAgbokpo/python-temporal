"""Unit tests for Employee Lifecycle Automation"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from app.models.payloads import (
    ClickUpTaskPayload,
    OnboardingInput,
    OffboardingInput,
    WorkflowType,
    TaskStatus,
)


class TestClickUpTaskPayload:
    """Test ClickUpTaskPayload model"""

    def test_onboarding_workflow_detection(self):
        """Test onboarding workflow is detected correctly"""
        payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Onboarding Requests",
            status="approved",
            employee_name="John Doe",
            work_email="john@example.com",
            role="Engineer",
            provision_access=True,
        )
        
        assert payload.get_workflow_type() == WorkflowType.ONBOARDING

    def test_offboarding_workflow_detection(self):
        """Test offboarding workflow is detected correctly"""
        payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Offboarding Requests",
            status="approved",
            employee_name="John Doe",
            work_email="john@example.com",
        )
        
        assert payload.get_workflow_type() == WorkflowType.OFFBOARDING

    def test_no_workflow_for_non_approved(self):
        """Test no workflow is triggered for non-approved tasks"""
        payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Onboarding Requests",
            status="pending",
            employee_name="John Doe",
            work_email="john@example.com",
            role="Engineer",
        )
        
        assert payload.get_workflow_type() is None

    def test_no_workflow_without_provision_access(self):
        """Test onboarding not triggered without provision access"""
        payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Onboarding Requests",
            status="approved",
            employee_name="John Doe",
            work_email="john@example.com",
            role="Engineer",
            provision_access=False,
        )
        
        assert payload.get_workflow_type() is None

    def test_onboarding_validation(self):
        """Test onboarding validation"""
        valid_payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Onboarding Requests",
            status="approved",
            employee_name="John Doe",
            work_email="john@example.com",
            role="Engineer",
        )
        assert valid_payload.is_valid_onboarding()

        invalid_payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Onboarding Requests",
            status="approved",
            employee_name="",
            work_email="john@example.com",
            role="Engineer",
        )
        assert not invalid_payload.is_valid_onboarding()

    def test_offboarding_validation(self):
        """Test offboarding validation"""
        valid_payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Offboarding Requests",
            status="approved",
            employee_name="John Doe",
            work_email="john@example.com",
        )
        assert valid_payload.is_valid_offboarding()

        invalid_payload = ClickUpTaskPayload(
            task_id="task123",
            list_name="Offboarding Requests",
            status="approved",
            employee_name="John Doe",
            work_email="",
        )
        assert not invalid_payload.is_valid_offboarding()


class TestOnboardingInput:
    """Test OnboardingInput model"""

    def test_creation(self):
        """Test OnboardingInput creation"""
        input_data = OnboardingInput(
            task_id="task123",
            employee_name="John Doe",
            work_email="john@example.com",
            role="Engineer",
            github_username="johndoe",
            backend_team=True,
            frontend_team=False,
        )
        
        assert input_data.employee_name == "John Doe"
        assert input_data.work_email == "john@example.com"
        assert input_data.backend_team is True
        assert input_data.frontend_team is False


class TestOffboardingInput:
    """Test OffboardingInput model"""

    def test_creation(self):
        """Test OffboardingInput creation"""
        input_data = OffboardingInput(
            task_id="task123",
            employee_name="John Doe",
            work_email="john@example.com",
            github_username="johndoe",
            end_date="2024-12-31",
        )
        
        assert input_data.employee_name == "John Doe"
        assert input_data.work_email == "john@example.com"
        assert input_data.github_username == "johndoe"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
