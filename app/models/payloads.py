"""Data models for Employee Lifecycle Automation"""

from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any
from enum import Enum
from datetime import datetime


class WorkflowType(str, Enum):
    """Types of workflows that can be triggered"""
    ONBOARDING = "onboarding"
    OFFBOARDING = "offboarding"


class TaskStatus(str, Enum):
    """ClickUp task status values"""
    APPROVED = "approved"
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    REJECTED = "rejected"


@dataclass
class TeamMapping:
    """GitHub team mappings for roles"""
    backend_team: str = "Accelerate-backend"
    frontend_team: str = "Accelerate-frontend"
    devops_teams: List[str] = field(default_factory=lambda: ["Platform", "DevOps"])


@dataclass
class ClickUpTaskPayload:
    """Parsed ClickUp webhook payload"""
    task_id: str
    list_name: str
    status: str
    employee_name: str
    work_email: str
    role: str
    github_username: Optional[str] = None
    backend_team: bool = False
    frontend_team: bool = False
    devops_team: bool = False
    end_date: Optional[str] = None
    provision_access: bool = False
    checklist: Optional[Dict[str, Any]] = None

    def get_workflow_type(self) -> Optional[WorkflowType]:
        """Determine workflow type from payload"""
        if self.list_name == "Onboarding Requests" and self.status == "approved" and self.provision_access:
            return WorkflowType.ONBOARDING
        elif self.list_name == "Offboarding Requests" and self.status == "approved":
            return WorkflowType.OFFBOARDING
        return None

    def is_valid_onboarding(self) -> bool:
        """Validate required fields for onboarding"""
        return bool(self.employee_name and self.work_email and self.role)

    def is_valid_offboarding(self) -> bool:
        """Validate required fields for offboarding"""
        return bool(self.employee_name and self.work_email)


@dataclass
class OnboardingInput:
    """Workflow input for employee onboarding"""
    task_id: str
    employee_name: str
    work_email: str
    role: str
    github_username: Optional[str] = None
    backend_team: bool = False
    frontend_team: bool = False
    devops_team: bool = False
    team_mappings: TeamMapping = field(default_factory=TeamMapping)
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class OffboardingInput:
    """Workflow input for employee offboarding"""
    task_id: str
    employee_name: str
    work_email: str
    github_username: Optional[str] = None
    end_date: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class ActivityResult:
    """Generic activity result"""
    success: bool
    activity_name: str
    message: str
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@dataclass
class OnboardingResult:
    """Result of onboarding workflow"""
    success: bool
    employee_name: str
    work_email: str
    slack_created: bool = False
    zoho_created: bool = False
    github_added: bool = False
    github_teams_assigned: bool = False
    vpn_created: bool = False
    errors: List[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class OffboardingResult:
    """Result of offboarding workflow"""
    success: bool
    employee_name: str
    work_email: str
    slack_deactivated: bool = False
    github_removed: bool = False
    zoho_disabled: bool = False
    vpn_disabled: bool = False
    errors: List[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())


# Activity-level DTOs

@dataclass
class SlackUserResult:
    """Result of Slack user operation"""
    success: bool
    user_id: Optional[str] = None
    message: Optional[str] = None
    error: Optional[str] = None


@dataclass
class GitHubResult:
    """Result of GitHub operation"""
    success: bool
    username: Optional[str] = None
    message: Optional[str] = None
    error: Optional[str] = None


@dataclass
class ZohoMailboxResult:
    """Result of Zoho mailbox operation"""
    success: bool
    mailbox_id: Optional[str] = None
    message: Optional[str] = None
    error: Optional[str] = None


@dataclass
class VPNAccountResult:
    """Result of VPN account operation"""
    success: bool
    account_id: Optional[str] = None
    message: Optional[str] = None
    error: Optional[str] = None


@dataclass
class ClickUpUpdateResult:
    """Result of ClickUp task update"""
    success: bool
    task_id: str
    message: Optional[str] = None
    error: Optional[str] = None
