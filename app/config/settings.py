"""Configuration for Employee Lifecycle Automation Platform"""

import os
from dataclasses import dataclass
from typing import Optional


@dataclass
class TemporalConfig:
    """Temporal server configuration"""
    address: str = os.getenv("TEMPORAL_ADDRESS", "localhost:7233")
    namespace: str = os.getenv("TEMPORAL_NAMESPACE", "default")
    task_queue: str = os.getenv("TEMPORAL_TASK_QUEUE", "lifecycle-task-queue")


@dataclass
class SlackConfig:
    """Slack API configuration"""
    token: str = os.getenv("SLACK_BOT_TOKEN", "")
    workspace_id: str = os.getenv("SLACK_WORKSPACE_ID", "")
    notification_channel: str = os.getenv("SLACK_NOTIFICATION_CHANNEL", "#onboarding-automation")

    def validate(self):
        if not self.token:
            raise ValueError("SLACK_BOT_TOKEN is required")


@dataclass
class GitHubConfig:
    """GitHub API configuration"""
    token: str = os.getenv("GITHUB_TOKEN", "")
    org: str = os.getenv("GITHUB_ORG", "")

    def validate(self):
        if not self.token:
            raise ValueError("GITHUB_TOKEN is required")
        if not self.org:
            raise ValueError("GITHUB_ORG is required")


@dataclass
class ZohoConfig:
    """Zoho Admin API configuration"""
    client_id: str = os.getenv("ZOHO_CLIENT_ID", "")
    client_secret: str = os.getenv("ZOHO_CLIENT_SECRET", "")
    refresh_token: str = os.getenv("ZOHO_REFRESH_TOKEN", "")
    org_id: str = os.getenv("ZOHO_ORG_ID", "")
    domain: str = os.getenv("ZOHO_DOMAIN", "com")

    def validate(self):
        required = ["client_id", "client_secret", "refresh_token", "org_id"]
        for field in required:
            if not getattr(self, field):
                raise ValueError(f"ZOHO_{field.upper()} is required")


@dataclass
class VPNConfig:
    """VPN abstraction service configuration"""
    api_url: str = os.getenv("VPN_API_URL", "")
    api_key: str = os.getenv("VPN_API_KEY", "")
    provider: str = os.getenv("VPN_PROVIDER", "forticlient")  # forticlient, openvpn, etc.

    def validate(self):
        if not self.api_url or not self.api_key:
            raise ValueError("VPN_API_URL and VPN_API_KEY are required")


@dataclass
class ClickUpConfig:
    """ClickUp API configuration"""
    token: str = os.getenv("CLICKUP_TOKEN", "")
    webhook_secret: str = os.getenv("CLICKUP_WEBHOOK_SECRET", "")

    def validate(self):
        if not self.token:
            raise ValueError("CLICKUP_TOKEN is required")
        if not self.webhook_secret:
            raise ValueError("CLICKUP_WEBHOOK_SECRET is required")


@dataclass
class AppConfig:
    """Main application configuration"""
    temporal: TemporalConfig
    slack: SlackConfig
    github: GitHubConfig
    zoho: ZohoConfig
    vpn: VPNConfig
    clickup: ClickUpConfig
    debug: bool = os.getenv("DEBUG", "false").lower() == "true"
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

    @classmethod
    def from_env(cls) -> "AppConfig":
        """Create config from environment variables"""
        config = cls(
            temporal=TemporalConfig(),
            slack=SlackConfig(),
            github=GitHubConfig(),
            zoho=ZohoConfig(),
            vpn=VPNConfig(),
            clickup=ClickUpConfig(),
        )
        # Validate all configs
        config.slack.validate()
        config.github.validate()
        config.zoho.validate()
        config.vpn.validate()
        config.clickup.validate()
        return config


def get_config() -> AppConfig:
    """Get application configuration singleton"""
    return AppConfig.from_env()
