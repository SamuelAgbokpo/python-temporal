# Integration Guide: Employee Lifecycle Automation

This guide provides step-by-step instructions for integrating the Employee Lifecycle Automation platform with your external services.

## Table of Contents

1. [Slack Integration](#slack-integration)
2. [GitHub Integration](#github-integration)
3. [Zoho Integration](#zoho-integration)
4. [VPN Integration](#vpn-integration)
5. [ClickUp Integration](#clickup-integration)
6. [Testing Webhooks](#testing-webhooks)

---

## Slack Integration

### Setup Steps

1. **Create a Slack App**
   - Go to https://api.slack.com/apps
   - Click "Create New App"
   - Choose "From scratch"
   - Name it "Employee Lifecycle Automation"
   - Select your workspace

2. **Configure OAuth & Permissions**
   - Go to "OAuth & Permissions" in left sidebar
   - Under "Bot Token Scopes", add:
     - `users:read` - Read user info
     - `users:read.email` - Read user emails
     - `users.admin:read` - Read admin info
     - `users.admin:write` - Invite/deactivate users
     - `chat:write` - Post messages to channels
   - Click "Install to Workspace"
   - Copy the "Bot User OAuth Token" (starts with `xoxb-`)

3. **Get Workspace ID**
   - In Slack, go to Workspace Settings
   - URL format: `slack.com/workspace_id-XXXXXXXXX/...`
   - Copy the workspace ID (after `/` and before `-`)

4. **Update .env**
   ```env
   SLACK_BOT_TOKEN=xoxb-your-token-here
   SLACK_WORKSPACE_ID=T0XXXXXXXX
   SLACK_NOTIFICATION_CHANNEL=#onboarding-automation
   ```

5. **Create notification channel**
   - In Slack, create `#onboarding-automation` channel
   - Invite the bot to the channel

### Testing Slack Integration

```python
import asyncio
from app.config.settings import SlackConfig
from app.services.slack_service import SlackService

async def test():
    config = SlackConfig()
    service = SlackService(config)
    
    # Test invite
    result = await service.invite_user("test@company.com")
    print(f"Invite result: {result}")
    
    # Test message
    result = await service.post_message("#onboarding-automation", "Test message")
    print(f"Message result: {result}")

asyncio.run(test())
```

---

## GitHub Integration

### Setup Steps

1. **Create Personal Access Token**
   - Go to https://github.com/settings/tokens
   - Click "Generate new token (classic)"
   - Give it a descriptive name: "Employee Lifecycle Automation"
   - Select scopes:
     - `admin:org_hook` - Manage webhooks
     - `admin:org` - Manage organization
     - `read:org` - List organization info
   - Click "Generate token"
   - Copy the token (starts with `ghp_`)

2. **Verify Organization Access**
   - Go to https://github.com/orgs/YOUR-ORG/people
   - Verify you're an org owner or have admin permissions

3. **Update .env**
   ```env
   GITHUB_TOKEN=ghp_your-token-here
   GITHUB_ORG=your-organization-name
   ```

4. **Verify GitHub Teams**
   - Go to https://github.com/orgs/YOUR-ORG/teams
   - Ensure these teams exist (or update workflow):
     - `accelerate-backend`
     - `accelerate-frontend`
     - `platform`
     - `devops`

### Testing GitHub Integration

```python
import asyncio
from app.config.settings import GitHubConfig
from app.services.github_service import GitHubService

async def test():
    config = GitHubConfig()
    service = GitHubService(config)
    
    # Test add user
    result = await service.add_user_to_org("testuser")
    print(f"Add user result: {result}")
    
    # Test assign teams
    result = await service.assign_teams("testuser", backend=True, frontend=False)
    print(f"Assign teams result: {result}")

asyncio.run(test())
```

---

## Zoho Integration

### Setup Steps

1. **Create OAuth Application**
   - Go to https://accounts.zoho.com/developerconsole
   - Click "Add Client"
   - Choose "Web-based Applications"
   - Set Authorized Redirect URIs: `http://localhost:8000/callback`
   - Save and note: Client ID, Client Secret

2. **Get Refresh Token**
   - Use this flow to get initial refresh token:
   ```bash
   # 1. Get authorization code
   https://accounts.zoho.com/oauth/v2/auth?response_type=code&client_id=YOUR_CLIENT_ID&scope=ZohoAdmin.organization.READ,ZohoAdmin.organization.CREATE&redirect_uri=http://localhost:8000/callback&access_type=offline

   # 2. Exchange for tokens
   curl -X POST "https://accounts.zoho.com/oauth/v2/token" \
     -d "client_id=YOUR_CLIENT_ID" \
     -d "client_secret=YOUR_CLIENT_SECRET" \
     -d "code=AUTHORIZATION_CODE" \
     -d "grant_type=authorization_code" \
     -d "redirect_uri=http://localhost:8000/callback"
   ```
   - Save the `refresh_token` from response

3. **Get Organization ID**
   - Log into Zoho Admin: https://admin.zoho.com
   - Go to Organization > Settings
   - Copy Organization ID

4. **Determine Zoho Domain**
   - com (default, USA)
   - eu (Europe)
   - in (India)
   - etc.

5. **Update .env**
   ```env
   ZOHO_CLIENT_ID=your-client-id
   ZOHO_CLIENT_SECRET=your-client-secret
   ZOHO_REFRESH_TOKEN=your-refresh-token
   ZOHO_ORG_ID=your-org-id
   ZOHO_DOMAIN=com
   ```

### Testing Zoho Integration

```python
import asyncio
from app.config.settings import ZohoConfig
from app.services.zoho_service import ZohoService

async def test():
    config = ZohoConfig()
    service = ZohoService(config)
    
    # Test create mailbox
    result = await service.create_mailbox("test@company.com", "Test User")
    print(f"Create mailbox result: {result}")

asyncio.run(test())
```

---

## VPN Integration

### Setup Steps

1. **Identify VPN Provider**
   - Determine your VPN provider (FortiClient, OpenVPN, etc.)
   - Get API endpoint and authentication method

2. **Generate API Credentials**
   - Consult your VPN provider's documentation
   - Generate API key/token with user management permissions

3. **Determine API Endpoint**
   - Get the base URL for VPN API
   - Example: `https://vpn.company.com/api` or `https://vpn.company.com:8443/api`

4. **Update .env**
   ```env
   VPN_API_URL=https://vpn.company.com/api
   VPN_API_KEY=your-api-key
   VPN_PROVIDER=forticlient
   ```

### VPN Service Abstraction

The VPN service is abstracted to work with multiple providers. If using a different provider, you may need to modify:

- `app/services/vpn_service.py` - Update API calls for your provider
- Request/response format handling
- Authentication method

### Testing VPN Integration

```python
import asyncio
from app.config.settings import VPNConfig
from app.services.vpn_service import VPNService

async def test():
    config = VPNConfig()
    service = VPNService(config)
    
    # Test create account
    result = await service.create_account("test@company.com", "Test User")
    print(f"Create account result: {result}")

asyncio.run(test())
```

---

## ClickUp Integration

### Setup Steps

1. **Get ClickUp API Token**
   - Log in to ClickUp
   - Go to Settings > Integrations > API
   - Click "Generate" for Token
   - Copy the token (starts with `pk_`)

2. **Create Custom Lists**
   - In ClickUp, create two lists:
     - "Onboarding Requests"
     - "Offboarding Requests"
   - Note the list IDs from URLs

3. **Create Custom Fields**
   For "Onboarding Requests" list:
   - Employee Name (Text)
   - Work Email (Email)
   - Role (Text)
   - GitHub Username (Text)
   - Backend Team (Checkbox)
   - Frontend Team (Checkbox)
   - DevOps Team (Checkbox)
   - Provision Access (Checkbox)

   For "Offboarding Requests" list:
   - Employee Name (Text)
   - Work Email (Email)
   - GitHub Username (Text)
   - End Date (Date)

4. **Setup Webhook Secret**
   - Generate a secure random string for webhook authentication
   - This should be cryptographically random (min 32 chars)
   - Example: `openssl rand -base64 32`

5. **Update .env**
   ```env
   CLICKUP_TOKEN=pk_your-token-here
   CLICKUP_WEBHOOK_SECRET=your-webhook-secret
   ```

6. **Register ClickUp Webhook**
   - In ClickUp, go to Workspace > Integrations > Webhooks
   - Add webhook:
     - URL: `https://your-domain.com/clickup/webhook`
     - Events: "Task Updated", "Task Created"
     - Include webhook secret in your system configuration

### Testing ClickUp Integration

```python
import asyncio
from app.config.settings import ClickUpConfig
from app.services.clickup_service import ClickUpService

async def test():
    config = ClickUpConfig()
    service = ClickUpService(config)
    
    task_id = "YOUR_TEST_TASK_ID"
    
    # Test add comment
    result = await service.add_comment(task_id, "✅ Onboarding started")
    print(f"Add comment result: {result}")
    
    # Test update status
    result = await service.update_task_status(task_id, "in_progress")
    print(f"Update status result: {result}")

asyncio.run(test())
```

---

## Testing Webhooks

### Using cURL

Test onboarding webhook:

```bash
curl -X POST http://localhost:8000/clickup/webhook \
  -H "Content-Type: application/json" \
  -H "X-Signature: your-hmac-sha256-signature" \
  -d @tests/example_payloads.json
```

### Using Python

```python
import json
import hmac
import hashlib
import requests

from tests.example_payloads import get_onboarding_payload

# Get payload
payload = get_onboarding_payload(
    employee_name="Jane Doe",
    work_email="jane@company.com",
    github_username="janedoe"
)

# Calculate signature
raw_body = json.dumps(payload).encode()
webhook_secret = "your-webhook-secret"
signature = hmac.new(
    webhook_secret.encode(),
    raw_body,
    hashlib.sha256,
).hexdigest()

# Send webhook
headers = {
    "Content-Type": "application/json",
    "X-Signature": signature,
}

response = requests.post(
    "http://localhost:8000/clickup/webhook",
    json=payload,
    headers=headers,
)

print(f"Status: {response.status_code}")
print(f"Response: {response.json()}")
```

### Monitoring Webhook Processing

1. Check application logs:
   ```bash
   tail -f logs/lifecycle-automation.log
   ```

2. View Temporal UI:
   - Open http://localhost:8081
   - Search for workflow: `onboarding-*` or `offboarding-*`
   - Check execution timeline and activity logs

3. Check ClickUp task:
   - Task should have new comments with results
   - Status should update when workflow completes

---

## Troubleshooting

### Webhook not triggering

1. Verify webhook secret in `.env` matches ClickUp configuration
2. Check request headers include `X-Signature`
3. Verify list names are exact match: "Onboarding Requests", "Offboarding Requests"
4. Check custom field names match exactly (case-sensitive)

### Activities failing

1. Verify credentials in `.env` are correct
2. Check external service rate limits
3. Look for error messages in Temporal UI
4. Verify network connectivity (firewall, proxies, etc.)

### Workflow timeouts

1. Check if external service is slow
2. Increase activity timeout in workflow:
   ```python
   start_to_close_timeout=timedelta(seconds=120)
   ```
3. Check for issues with service stability

---

## Next Steps

1. Complete all integrations following this guide
2. Test each integration individually
3. Run end-to-end workflow test
4. Monitor logs and Temporal UI
5. Set up alerts and monitoring
6. Configure backup error notifications
