# Employee Lifecycle Automation Platform

Employee Lifecycle Automation Platform that automates onboarding and offboarding workflows using Temporal, FastAPI, and ClickUp webhooks.

## Overview

This platform integrates with ClickUp to automatically trigger employee onboarding and offboarding workflows. When an HR team marks an employee for onboarding or offboarding in ClickUp, the system automatically:

1. **Onboarding:**
   - Creates Slack account
   - Creates Zoho mailbox
   - Adds to GitHub organization
   - Assigns GitHub teams
   - Creates VPN account
   - Posts summary to Slack
   - Updates ClickUp task

2. **Offboarding:**
   - Deactivates Slack account
   - Removes from GitHub organization
   - Disables Zoho mailbox
   - Disables VPN account
   - Posts summary to Slack
   - Updates ClickUp task

## Architecture

```
ClickUp Webhook
    ↓
FastAPI Endpoint
    ↓
Webhook Handler (validates signature)
    ↓
Temporal Client
    ↓
Temporal Workflow (onboarding/offboarding)
    ↓
Parallel Activities
    ├── Slack Service
    ├── GitHub Service
    ├── Zoho Service
    ├── VPN Service
    └── ClickUp Service
```

## Requirements

- Python 3.11+
- Temporal server running
- External service credentials:
  - Slack Bot Token
  - GitHub OAuth Token
  - Zoho Admin credentials
  - VPN API credentials
  - ClickUp API Token

## Installation

### 1. Clone and Install

```bash
cd platform-temporal
pip install -r requirements.txt
```

### 2. Environment Setup

Copy `.env.example` to `.env` and configure all services:

```bash
cp .env.example .env
```

Edit `.env` with your credentials:

```env
# Temporal
TEMPORAL_ADDRESS=localhost:7233
TEMPORAL_NAMESPACE=default
TEMPORAL_TASK_QUEUE=lifecycle-task-queue

# Slack
SLACK_BOT_TOKEN=xoxb-your-token
SLACK_WORKSPACE_ID=T0XXXXXXXX
SLACK_NOTIFICATION_CHANNEL=#onboarding-automation

# GitHub
GITHUB_TOKEN=ghp_your-token
GITHUB_ORG=your-org-name

# Zoho
ZOHO_CLIENT_ID=your-client-id
ZOHO_CLIENT_SECRET=your-client-secret
ZOHO_REFRESH_TOKEN=your-refresh-token
ZOHO_ORG_ID=your-org-id
ZOHO_DOMAIN=com

# VPN
VPN_API_URL=https://vpn.example.com/api
VPN_API_KEY=your-api-key
VPN_PROVIDER=forticlient

# ClickUp
CLICKUP_TOKEN=pk_your-token
CLICKUP_WEBHOOK_SECRET=your-webhook-secret

# API
API_HOST=0.0.0.0
API_PORT=8000
LOG_LEVEL=INFO
DEBUG=false
```

### 3. Start Temporal (if not running)

```bash
# Using Docker
docker run -it -p 7233:7233 --name temporal temporaltech/auto-setup:latest
```

### 4. Run the Service

```bash
python app/lifecycle_main.py
```

The API will start on `http://localhost:8000`

Check health: `http://localhost:8000/health`

## Configuration

### Slack Setup

1. Create Slack Bot at https://api.slack.com/apps
2. Add Bot Token Scopes:
   - `users:read`
   - `users:read.email`
   - `users.admin:read`
   - `users.admin:write`
   - `chat:write`
3. Generate Bot Token and add to `.env`

### GitHub Setup

1. Create Personal Access Token at https://github.com/settings/tokens
2. Required permissions:
   - `admin:org_hook` (for webhooks)
   - `admin:org` (for org management)
   - `read:org` (for listing teams)
3. Add token to `.env`

### Zoho Setup

1. Register OAuth app at https://accounts.zoho.com/developerconsole
2. Generate Client ID and Secret
3. Get Refresh Token using OAuth flow
4. Add organization ID and credentials to `.env`

### VPN Setup

Configure VPN provider API credentials in `.env`. The abstraction supports multiple providers (forticlient, openvpn, etc.)

### ClickUp Setup

1. Get API Token from ClickUp workspace settings
2. Create webhook secret for security
3. Add lists: "Onboarding Requests" and "Offboarding Requests"
4. Create custom fields:
   - Employee Name (text)
   - Work Email (email)
   - Role (text)
   - GitHub Username (text)
   - Backend Team (checkbox)
   - Frontend Team (checkbox)
   - DevOps Team (checkbox)
   - End Date (date, for offboarding)
   - Provision Access (checkbox, for onboarding)

## API Endpoints

### Health Check

```
GET /health
```

Response:
```json
{
  "status": "healthy",
  "service": "lifecycle-automation"
}
```

### ClickUp Webhook

```
POST /clickup/webhook
```

Endpoint receives ClickUp events and automatically triggers appropriate workflows.

## Workflows

### Onboarding Workflow

```python
from app.models.payloads import OnboardingInput

input_data = OnboardingInput(
    task_id="task_123",
    employee_name="John Doe",
    work_email="john@company.com",
    role="Senior Engineer",
    github_username="johndoe",
    backend_team=True,
    frontend_team=False,
    devops_team=False,
)
```

Workflow steps:
1. Validate request
2. Create Slack account
3. Create Zoho mailbox
4. Add to GitHub organization
5. Assign GitHub teams
6. Create VPN account
7. Post summary to Slack
8. Update ClickUp task

### Offboarding Workflow

```python
from app.models.payloads import OffboardingInput

input_data = OffboardingInput(
    task_id="task_456",
    employee_name="Jane Smith",
    work_email="jane@company.com",
    github_username="janesmith",
    end_date="2024-12-31",
)
```

Workflow steps:
1. Validate request
2. Deactivate Slack account
3. Remove from GitHub organization
4. Disable Zoho mailbox
5. Disable VPN account
6. Post summary to Slack
7. Update ClickUp task

## Services

### SlackService

Handles Slack user management and notifications.

```python
from app.services.slack_service import SlackService

service = SlackService(config.slack)
result = await service.invite_user("user@company.com")
result = await service.deactivate_user("user@company.com")
result = await service.post_message("#channel", "message")
```

### GitHubService

Handles GitHub organization and team management.

```python
from app.services.github_service import GitHubService

service = GitHubService(config.github)
result = await service.add_user_to_org("username")
result = await service.assign_teams("username", backend=True, frontend=False)
result = await service.remove_user_from_org("username")
```

### ZohoService

Handles Zoho mailbox management.

```python
from app.services.zoho_service import ZohoService

service = ZohoService(config.zoho)
result = await service.create_mailbox("user@company.com", "User Name")
result = await service.disable_mailbox("user@company.com")
```

### VPNService

Handles VPN account management.

```python
from app.services.vpn_service import VPNService

service = VPNService(config.vpn)
result = await service.create_account("user@company.com", "User Name")
result = await service.disable_account("user@company.com")
```

### ClickUpService

Handles ClickUp task updates.

```python
from app.services.clickup_service import ClickUpService

service = ClickUpService(config.clickup)
result = await service.add_comment("task_id", "comment text")
result = await service.update_checklist("task_id", {"item": {"resolved": True}})
result = await service.update_task_status("task_id", "completed")
```

## Testing

Run tests with pytest:

```bash
pytest tests/ -v
```

Example payloads for manual testing:

```python
from tests.example_payloads import get_onboarding_payload, get_offboarding_payload

# Get example payloads
onboarding = get_onboarding_payload(employee_name="Jane Doe")
offboarding = get_offboarding_payload(employee_name="John Smith")
```

## Project Structure

```
app/
├── api/
│   └── clickup_webhook.py       # Webhook handler
├── activities/
│   ├── slack_activity.py        # Slack activities
│   ├── github_activity.py       # GitHub activities
│   ├── zoho_activity.py         # Zoho activities
│   ├── vpn_activity.py          # VPN activities
│   └── clickup_activity.py      # ClickUp activities
├── workflows/
│   ├── onboarding_workflow.py   # Onboarding workflow
│   └── offboarding_workflow.py  # Offboarding workflow
├── services/
│   ├── slack_service.py         # Slack API client
│   ├── github_service.py        # GitHub API client
│   ├── zoho_service.py          # Zoho API client
│   ├── vpn_service.py           # VPN API client
│   └── clickup_service.py       # ClickUp API client
├── models/
│   └── payloads.py              # Data models
├── config/
│   └── settings.py              # Configuration
├── workers/
│   └── lifecycle_worker.py      # Temporal worker
├── app.py                       # FastAPI setup
└── lifecycle_main.py            # Entry point

tests/
├── test_models.py               # Unit tests
└── example_payloads.py          # Example webhooks
```

## Key Design Patterns

### Replay-Safe Workflows

All workflow code uses only input parameters and activity results—no external calls or non-deterministic operations.

### Idempotent Activities

Each activity is idempotent. Calling it multiple times with same inputs produces same result without side effects.

### Retry Policies

All activities have configurable retry policies with exponential backoff:

```python
retry_policy = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=60),
    maximum_attempts=3,
)
```

### Parallel Execution

Provisioning activities run in parallel using `asyncio.gather()` for efficiency.

### Error Handling

All failures are captured and reported in ClickUp task updates and Slack notifications.

## Monitoring

### Temporal UI

Access Temporal UI at `http://localhost:8081` (if running with Docker compose)

View workflow executions, activities, and debug information.

### Logs

Structured logging with timestamps and levels:

```
2024-05-26 10:30:45 - app.workflows.onboarding_workflow - INFO - Starting onboarding workflow for John Doe
2024-05-26 10:30:46 - app.activities.slack_activity - INFO - [Activity] invite_slack_user: john@company.com
```

## Troubleshooting

### Webhook not triggering

1. Verify webhook secret in `.env`
2. Check ClickUp webhook configuration
3. Verify list names and custom field names match
4. Check API logs for signature verification errors

### Activities failing

1. Verify service credentials in `.env`
2. Check service rate limits
3. Review activity logs in Temporal UI
4. Verify network connectivity to external services

### Workflow timeouts

Increase activity timeouts in workflow definition:

```python
start_to_close_timeout=timedelta(seconds=120)
```

## Security

- All secrets stored in environment variables (never in code)
- Webhook signature validation with HMAC-SHA256
- Activity logging for audit trail
- No sensitive data in workflow logs
- SSL/TLS recommended for production

## Contributing

1. Add new services in `app/services/`
2. Add activities in `app/activities/`
3. Update workflows as needed
4. Add tests in `tests/`
5. Update documentation

## License

Proprietary - Accelerate Development Platform

## Support

For issues or questions:
1. Check Temporal UI for workflow execution details
2. Review structured logs
3. Verify external service credentials
4. Contact platform team
