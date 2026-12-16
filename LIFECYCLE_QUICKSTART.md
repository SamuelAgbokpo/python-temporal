# Quick Start Guide

## 60-Second Setup

### 1. Install
```bash
pip install -r requirements.txt
```

### 2. Configure
```bash
cp .env.example .env
# Edit .env with your credentials (see LIFECYCLE_INTEGRATION_GUIDE.md)
```

### 3. Run
```bash
# Terminal 1: Start Temporal (if not running)
docker run -it -p 7233:7233 --name temporal temporaltech/auto-setup:latest

# Terminal 2: Start the application
python app/lifecycle_main.py
```

### 4. Test
```bash
# Check health
curl http://localhost:8000/health

# View Temporal UI
open http://localhost:8081
```

---

## Configuration Checklist

- [ ] Slack Bot Token (from https://api.slack.com/apps)
- [ ] GitHub Personal Access Token (from https://github.com/settings/tokens)
- [ ] Zoho OAuth credentials (from https://accounts.zoho.com/developerconsole)
- [ ] VPN API credentials
- [ ] ClickUp API token (from ClickUp workspace settings)
- [ ] ClickUp webhook secret (random string)
- [ ] Temporal address (default: localhost:7233)

---

## Integration Setup

See detailed guides:
- **Slack:** [LIFECYCLE_INTEGRATION_GUIDE.md](LIFECYCLE_INTEGRATION_GUIDE.md#slack-integration)
- **GitHub:** [LIFECYCLE_INTEGRATION_GUIDE.md](LIFECYCLE_INTEGRATION_GUIDE.md#github-integration)
- **Zoho:** [LIFECYCLE_INTEGRATION_GUIDE.md](LIFECYCLE_INTEGRATION_GUIDE.md#zoho-integration)
- **VPN:** [LIFECYCLE_INTEGRATION_GUIDE.md](LIFECYCLE_INTEGRATION_GUIDE.md#vpn-integration)
- **ClickUp:** [LIFECYCLE_INTEGRATION_GUIDE.md](LIFECYCLE_INTEGRATION_GUIDE.md#clickup-integration)

---

## Test Onboarding Workflow

```bash
# Generate test signature
python3 << 'EOF'
import json
import hmac
import hashlib

payload = {
    "event": "taskCreated",
    "task": {
        "id": "test123",
        "name": "John Doe - Onboarding",
        "status": {"status": "approved"},
        "custom_fields": [
            {"name": "Employee Name", "value": "John Doe"},
            {"name": "Work Email", "value": "john@company.com"},
            {"name": "Role", "value": "Engineer"},
            {"name": "GitHub Username", "value": "johndoe"},
            {"name": "Backend Team", "value": True},
            {"name": "Provision Access", "value": True},
        ]
    },
    "list": {"name": "Onboarding Requests"}
}

raw_body = json.dumps(payload).encode()
secret = "your-webhook-secret"
signature = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()

print(f"Signature: {signature}")
print(f"Payload: {json.dumps(payload)}")
EOF

# Send webhook
curl -X POST http://localhost:8000/clickup/webhook \
  -H "Content-Type: application/json" \
  -H "X-Signature: YOUR_SIGNATURE_HERE" \
  -d @payload.json
```

---

## Monitor Workflow

1. Open Temporal UI: http://localhost:8081
2. Search for workflow: `onboarding-*`
3. View execution timeline
4. Check activity results
5. Monitor logs

---

## Documentation

- **Full README:** [LIFECYCLE_README.md](LIFECYCLE_README.md)
- **Integration Guide:** [LIFECYCLE_INTEGRATION_GUIDE.md](LIFECYCLE_INTEGRATION_GUIDE.md)
- **Deployment Guide:** [LIFECYCLE_DEPLOYMENT_GUIDE.md](LIFECYCLE_DEPLOYMENT_GUIDE.md)
- **Delivery Summary:** [LIFECYCLE_DELIVERY_SUMMARY.md](LIFECYCLE_DELIVERY_SUMMARY.md)

---

## Troubleshooting

### API not responding
```bash
# Check if running
curl http://localhost:8000/health

# Check logs
docker logs lifecycle-api  # or check console output
```

### Workflow not starting
1. Check ClickUp custom field names match exactly
2. Verify webhook secret in .env
3. Check API logs for signature errors
4. Ensure list name is exact: "Onboarding Requests" or "Offboarding Requests"

### Activity failures
1. Verify service credentials in .env
2. Check external service status
3. Review Temporal UI activity logs
4. Check network connectivity

---

## Support

For detailed setup instructions, see:
- Integration Guide: [LIFECYCLE_INTEGRATION_GUIDE.md](LIFECYCLE_INTEGRATION_GUIDE.md)
- Deployment Guide: [LIFECYCLE_DEPLOYMENT_GUIDE.md](LIFECYCLE_DEPLOYMENT_GUIDE.md)
- Full Documentation: [LIFECYCLE_README.md](LIFECYCLE_README.md)
