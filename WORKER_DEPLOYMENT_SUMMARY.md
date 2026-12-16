# Customer Support Roster Worker Deployment Summary

## Overview

This document summarizes the deployment configuration for the Customer Support Roster Worker service. The worker is deployed as a persistent systemd service that processes roster synchronization tasks from the `support-roster-queue` task queue every 24 hours.

## What Has Been Configured

### 1. Systemd Service File ✓

**File**: `.github/customer-support-roster-worker.service`

A systemd service unit file has been created with the following configuration:
- **Service Name**: `customer-support-roster-worker.service`
- **Type**: Simple (long-running process)
- **User**: ubuntu
- **Working Directory**: `/home/ubuntu/platform-temporal`
- **Command**: `python -m customer_support_roaster.worker`
- **Restart Policy**: Always restart with 10-second delay
- **Logging**: Journalctl system logging
- **Auto-start**: Enabled on system boot

### 2. CI/CD Pipeline Integration ✓

All three CI/CD pipelines have been updated to include worker service restart:

#### Dev Pipeline (`.github/workflows/dev-pipeline.yaml`)
- Added: `sudo systemctl restart customer-support-roster-worker.service`
- Added: `sudo systemctl is-active customer-support-roster-worker.service` (health check)
- Triggers on: Push to `dev` branch

#### Staging Pipeline (`.github/workflows/staging-pipeline.yaml`)
- Added: `sudo systemctl restart customer-support-roster-worker.service`
- Added: `sudo systemctl is-active customer-support-roster-worker.service` (health check)
- Triggers on: Push to `staging` branch

#### Production Pipeline (`.github/workflows/prod-pipeline.yaml`)
- Added: `sudo systemctl stop customer-support-roster-worker.service`
- Added: `sudo systemctl start customer-support-roster-worker.service`
- Added: `sudo systemctl status customer-support-roster-worker.service` (health check)
- Triggers on: Push to `prod` branch

### 3. Documentation ✓

#### Main Deployment Guide
**File**: `WORKER_DEPLOYMENT_GUIDE.md`

Comprehensive guide covering:
- Component overview
- Prerequisites
- Step-by-step deployment instructions
- Service configuration details
- Environment setup
- Service management commands
- Schedule management
- CI/CD integration details
- Troubleshooting procedures
- Monitoring guidelines
- Security considerations

#### Deployment Checklist
**File**: `WORKER_DEPLOYMENT_CHECKLIST.md`

Detailed checklist including:
- Pre-deployment requirements
- Phase-by-phase deployment steps
- Configuration validation
- Service health checks
- Troubleshooting procedures
- Rollback procedures
- Quick command reference

### 4. Helper Scripts ✓

#### Setup Script
**File**: `setup-worker-service.sh`

Automated deployment script that:
- Verifies prerequisites
- Installs service file to systemd
- Reloads systemd daemon
- Enables auto-start
- Starts the service
- Verifies successful startup
- Provides next steps

Usage:
```bash
sudo bash /home/ubuntu/platform-temporal/setup-worker-service.sh
```

#### Monitoring Script
**File**: `check-worker-status.sh`

Quick status monitoring script that provides:
- Service status overview
- Recent service logs
- Running process information
- Configuration details
- Environment variables
- Service file information
- Quick action commands

Usage:
```bash
bash /home/ubuntu/platform-temporal/check-worker-status.sh
```

## Deployment Workflow

### Initial Deployment

1. **Copy Service File**
   ```bash
   sudo cp /home/ubuntu/platform-temporal/.github/customer-support-roster-worker.service /etc/systemd/system/
   ```

2. **Reload and Enable**
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable customer-support-roster-worker.service
   sudo systemctl start customer-support-roster-worker.service
   ```

3. **Register Schedule**
   ```bash
   cd /home/ubuntu/platform-temporal
   . venv/bin/activate
   python -m customer_support_roaster.scheduler register
   ```

4. **Verify**
   ```bash
   sudo systemctl status customer-support-roster-worker.service
   ```

**Or use the automated setup script:**
```bash
sudo bash /home/ubuntu/platform-temporal/setup-worker-service.sh
```

### On Every Deployment (CI/CD)

The CI/CD pipelines automatically:
1. Pull latest code
2. Install dependencies
3. Restart the worker service
4. Verify service is running
5. Report status

**No manual intervention required** - the pipelines handle everything.

## Configuration Details

### Environment Variables (.env)

Required environment variables in `/home/ubuntu/platform-temporal/.env`:

```
TEMPORAL_ADDRESS=<temporal-server>:7233
TEMPORAL_NAMESPACE=default
ROSTER_API_URL=http://localhost:8000/api/roster/sync
ROSTER_API_KEY=<your-api-key>
ROSTER_GOOGLE_CREDENTIALS_PATH=<path-to-google-credentials.json>
```

### Worker Configuration

Configured in `customer_support_roaster/config.py`:

| Setting | Value | Purpose |
|---------|-------|---------|
| `TASK_QUEUE` | `support-roster-queue` | Queue name for tasks |
| `TEMPORAL_ADDRESS` | localhost:7233 (default) | Temporal server address |
| `TEMPORAL_NAMESPACE` | default | Temporal namespace |
| `ROSTER_SYNC_INTERVAL_MINUTES` | 1440 (24 hours) | Schedule interval |
| `ROSTER_SCHEDULE_ID` | customer-support-roster-schedule | Schedule identifier |
| `ENABLE_ROSTER_SCHEDULE` | True | Enable scheduling |
| `ENABLE_SUPPORT_ROSTER_SYNC` | True | Enable sync feature |

## Service Management

### Common Commands

```bash
# Start/Stop/Restart
sudo systemctl start customer-support-roster-worker.service
sudo systemctl stop customer-support-roster-worker.service
sudo systemctl restart customer-support-roster-worker.service

# Check Status
sudo systemctl status customer-support-roster-worker.service
sudo systemctl is-active customer-support-roster-worker.service

# Enable/Disable Auto-start
sudo systemctl enable customer-support-roster-worker.service
sudo systemctl disable customer-support-roster-worker.service

# View Logs
sudo journalctl -u customer-support-roster-worker.service -f
sudo journalctl -u customer-support-roster-worker.service -n 100

# Schedule Management
cd /home/ubuntu/platform-temporal && . venv/bin/activate
python -m customer_support_roaster.scheduler register  # Register/verify schedule
python -m customer_support_roaster.scheduler pause    # Pause schedule
python -m customer_support_roaster.scheduler resume   # Resume schedule
python -m customer_support_roaster.scheduler trigger  # Manual trigger
```

## Monitoring & Health Checks

### Quick Status Check

```bash
bash /home/ubuntu/platform-temporal/check-worker-status.sh
```

### Real-time Log Monitoring

```bash
sudo journalctl -u customer-support-roster-worker.service -f
```

### Process Verification

```bash
ps aux | grep customer_support_roaster.worker
```

### Schedule Verification

The schedule should execute every 24 hours automatically. To verify:
- Check Temporal Web UI for workflow executions
- Review logs for successful executions
- Confirm roster data is updated

## Troubleshooting

### Service Won't Start

1. Check logs: `sudo journalctl -u customer-support-roster-worker.service -n 50`
2. Verify virtual environment: `ls -la /home/ubuntu/platform-temporal/venv/bin/python`
3. Test manually: `cd /home/ubuntu/platform-temporal && . venv/bin/activate && python -m customer_support_roaster.worker`

### Schedule Not Running

1. Register schedule: `python -m customer_support_roaster.scheduler register`
2. Check Temporal connectivity: `nc -zv <temporal-host> 7233`
3. Review configuration in `customer_support_roaster/config.py`

### High Resource Usage

1. Check logs for errors: `sudo journalctl -u customer-support-roster-worker.service -f`
2. Monitor process: `top -p $(pgrep -f customer_support_roaster.worker)`
3. Restart if needed: `sudo systemctl restart customer-support-roster-worker.service`

## Files Created/Modified

### New Files Created

| File | Purpose |
|------|---------|
| `.github/customer-support-roster-worker.service` | Systemd service unit file |
| `WORKER_DEPLOYMENT_GUIDE.md` | Main deployment documentation |
| `WORKER_DEPLOYMENT_CHECKLIST.md` | Deployment checklist and procedures |
| `setup-worker-service.sh` | Automated setup script |
| `check-worker-status.sh` | Status monitoring script |

### Files Modified

| File | Changes |
|------|---------|
| `.github/workflows/dev-pipeline.yaml` | Added worker service restart commands |
| `.github/workflows/staging-pipeline.yaml` | Added worker service restart commands |
| `.github/workflows/prod-pipeline.yaml` | Added worker service stop/start commands |

## Next Steps

1. **Immediate**: Review the deployment guide and checklist
2. **Setup**: Run the setup script on the deployment server
3. **Configure**: Ensure `.env` file has correct Temporal server address
4. **Register**: Run the scheduler registration command
5. **Monitor**: Use the status check script to verify operation
6. **Verify**: Check logs and Temporal UI for successful executions

## Support & References

- **Deployment Guide**: `WORKER_DEPLOYMENT_GUIDE.md`
- **Checklist**: `WORKER_DEPLOYMENT_CHECKLIST.md`
- **Setup Script**: `setup-worker-service.sh`
- **Status Script**: `check-worker-status.sh`
- **Service File**: `/etc/systemd/system/customer-support-roster-worker.service`
- **Temporal Docs**: https://docs.temporal.io/workers
- **Systemd Docs**: https://www.freedesktop.org/software/systemd/man/systemd.service.html

## Deployment Approval & Sign-off

| Role | Name | Date | Status |
|------|------|------|--------|
| Developer | - | - | Pending |
| DevOps Lead | Alabi | - | Pending |
| Operations | - | - | Pending |

---

**Configuration Status**: ✓ Complete
**Documentation Status**: ✓ Complete
**CI/CD Integration**: ✓ Complete
**Ready for Deployment**: ✓ Yes
