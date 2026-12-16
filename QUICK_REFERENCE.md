# Customer Support Roster Worker - Quick Reference Card

## Essential Information

| Item | Value |
|------|-------|
| **Service Name** | `customer-support-roster-worker.service` |
| **Deployment Path** | `/home/ubuntu/platform-temporal` |
| **Service File Location** | `/etc/systemd/system/customer-support-roster-worker.service` |
| **Worker Module** | `customer_support_roaster.worker` |
| **Task Queue** | `support-roster-queue` |
| **Schedule ID** | `customer-support-roster-schedule` |
| **Sync Interval** | 24 hours (1440 minutes) |
| **Temporal Server** | Configured in `.env` (default: localhost:7233) |
| **Temporal Namespace** | `default` |

## One-Time Setup

```bash
# 1. Install service
sudo cp /home/ubuntu/platform-temporal/.github/customer-support-roster-worker.service /etc/systemd/system/

# 2. Enable and start
sudo systemctl daemon-reload
sudo systemctl enable customer-support-roster-worker.service
sudo systemctl start customer-support-roster-worker.service

# 3. Register schedule
cd /home/ubuntu/platform-temporal
. venv/bin/activate
python -m customer_support_roaster.scheduler register

# Or use automated script:
sudo bash /home/ubuntu/platform-temporal/setup-worker-service.sh
```

## Service Management

| Action | Command |
|--------|---------|
| **Start** | `sudo systemctl start customer-support-roster-worker.service` |
| **Stop** | `sudo systemctl stop customer-support-roster-worker.service` |
| **Restart** | `sudo systemctl restart customer-support-roster-worker.service` |
| **Status** | `sudo systemctl status customer-support-roster-worker.service` |
| **Enable Auto-start** | `sudo systemctl enable customer-support-roster-worker.service` |
| **Disable Auto-start** | `sudo systemctl disable customer-support-roster-worker.service` |
| **Check if Active** | `sudo systemctl is-active customer-support-roster-worker.service` |

## Logging & Monitoring

| Action | Command |
|--------|---------|
| **Real-time Logs** | `sudo journalctl -u customer-support-roster-worker.service -f` |
| **Last 100 Lines** | `sudo journalctl -u customer-support-roster-worker.service -n 100` |
| **Last Hour** | `sudo journalctl -u customer-support-roster-worker.service --since="1 hour ago"` |
| **Process Check** | `ps aux \| grep customer_support_roaster.worker` |
| **Resource Usage** | `top -p $(pgrep -f customer_support_roaster.worker)` |
| **Quick Status** | `bash /home/ubuntu/platform-temporal/check-worker-status.sh` |

## Schedule Management

| Action | Command |
|--------|---------|
| **Register/Verify** | `python -m customer_support_roaster.scheduler register` |
| **Pause Schedule** | `python -m customer_support_roaster.scheduler pause` |
| **Resume Schedule** | `python -m customer_support_roaster.scheduler resume` |
| **Manual Trigger** | `python -m customer_support_roaster.scheduler trigger` |

> **Note**: Run all scheduler commands from `/home/ubuntu/platform-temporal` with activated venv:
> ```bash
> cd /home/ubuntu/platform-temporal && . venv/bin/activate
> ```

## Common Issues & Solutions

### Service Won't Start
```bash
# Check logs
sudo journalctl -u customer-support-roster-worker.service -n 50

# Test manually
cd /home/ubuntu/platform-temporal && . venv/bin/activate
python -m customer_support_roaster.worker
```

### Schedule Not Running
```bash
# Re-register schedule
cd /home/ubuntu/platform-temporal && . venv/bin/activate
python -m customer_support_roaster.scheduler register

# Verify Temporal connectivity
nc -zv <TEMPORAL_HOST> 7233
```

### Check Service Health
```bash
# Full status overview
bash /home/ubuntu/platform-temporal/check-worker-status.sh

# Or manual checks
sudo systemctl status customer-support-roster-worker.service
ps aux | grep customer_support_roaster.worker
sudo journalctl -u customer-support-roster-worker.service -f
```

## Configuration Files

| File | Purpose |
|------|---------|
| `.env` | Environment variables (TEMPORAL_ADDRESS, credentials, etc.) |
| `customer_support_roaster/config.py` | Worker configuration (queues, schedules, intervals) |
| `/etc/systemd/system/customer-support-roster-worker.service` | Systemd service definition |

## Important Directories

| Path | Purpose |
|------|---------|
| `/home/ubuntu/platform-temporal` | Main project directory |
| `/home/ubuntu/platform-temporal/venv` | Python virtual environment |
| `/home/ubuntu/platform-temporal/customer_support_roaster` | Worker module directory |
| `/home/ubuntu/platform-temporal/.github` | Service file and CI/CD configs |
| `/etc/systemd/system` | Systemd service files |
| `/var/log/journal` | Systemd journal logs |

## CI/CD Information

### Automatic Deployments

The following pipelines automatically restart the worker on code changes:

| Branch | Pipeline | Action |
|--------|----------|--------|
| `dev` | dev-pipeline.yaml | Restart service with health check |
| `staging` | staging-pipeline.yaml | Restart service with health check |
| `prod` | prod-pipeline.yaml | Stop & start service with health check |

**No manual intervention required** - deployments are fully automated via GitHub Actions.

## Environment Setup

Required `.env` variables:

```bash
TEMPORAL_ADDRESS=localhost:7233  # or your temporal server address
TEMPORAL_NAMESPACE=default
ROSTER_API_URL=http://localhost:8000/api/roster/sync
ROSTER_API_KEY=your-api-key-here
ROSTER_GOOGLE_CREDENTIALS_PATH=/path/to/credentials.json
```

## Documentation

- **Full Guide**: `WORKER_DEPLOYMENT_GUIDE.md` - Comprehensive deployment instructions
- **Checklist**: `WORKER_DEPLOYMENT_CHECKLIST.md` - Verification procedures
- **Summary**: `WORKER_DEPLOYMENT_SUMMARY.md` - Configuration overview
- **This File**: `QUICK_REFERENCE.md` - Quick lookup for common tasks

## Useful Links

- Temporal Docs: https://docs.temporal.io/workers
- Systemd Manual: https://www.freedesktop.org/software/systemd/man/
- GitHub Actions: https://github.com/infostrategytech/platform-temporal/actions
- Repository: https://github.com/infostrategytech/platform-temporal

## Emergency Contacts & Escalation

- **Worker Issues**: Check logs first → Review troubleshooting section → Escalate to DevOps
- **Schedule Issues**: Verify registration → Check Temporal connectivity → Review configuration
- **Deployment Issues**: Review CI/CD logs → Check service status → Verify prerequisites

---

**Last Updated**: 2024
**Service Version**: customer-support-roster-worker
**Status**: Active & Monitored
