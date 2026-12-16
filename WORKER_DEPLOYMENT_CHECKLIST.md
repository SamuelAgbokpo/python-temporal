# Customer Support Roster Worker - Deployment Checklist

## Pre-Deployment Requirements

- [ ] Repository cloned to `/home/ubuntu/platform-temporal`
- [ ] Python 3.11+ installed on deployment server
- [ ] Virtual environment created at `/home/ubuntu/platform-temporal/venv`
- [ ] All dependencies installed: `pip install -r requirements.txt`
- [ ] `.env` file configured with required variables
- [ ] Temporal server running and accessible
- [ ] Sudo access available on deployment server
- [ ] GitHub Actions secrets configured (AWS keys, instance IDs)

## Deployment Steps

### Phase 1: Service Installation

- [ ] Copy service file to systemd directory:
  ```bash
  sudo cp /home/ubuntu/platform-temporal/.github/customer-support-roster-worker.service /etc/systemd/system/
  ```

- [ ] Reload systemd daemon:
  ```bash
  sudo systemctl daemon-reload
  ```

- [ ] Enable service for auto-start:
  ```bash
  sudo systemctl enable customer-support-roster-worker.service
  ```

- [ ] Start the worker service:
  ```bash
  sudo systemctl start customer-support-roster-worker.service
  ```

- [ ] Verify service status:
  ```bash
  sudo systemctl status customer-support-roster-worker.service
  ```
  Expected: `active (running)`

### Phase 2: Schedule Registration

- [ ] Navigate to project directory:
  ```bash
  cd /home/ubuntu/platform-temporal
  ```

- [ ] Activate virtual environment:
  ```bash
  . venv/bin/activate
  ```

- [ ] Register the schedule:
  ```bash
  python -m customer_support_roaster.scheduler register
  ```
  Expected: Schedule registered successfully for `customer-support-roster-schedule`

- [ ] Verify schedule registration:
  ```bash
  python -m customer_support_roaster.scheduler register
  ```
  Should indicate schedule already exists

### Phase 3: CI/CD Verification

- [ ] Dev pipeline configuration updated: `.github/workflows/dev-pipeline.yaml`
  - [ ] Includes `sudo systemctl restart customer-support-roster-worker.service`
  - [ ] Includes status check: `sudo systemctl is-active customer-support-roster-worker.service`

- [ ] Staging pipeline configuration updated: `.github/workflows/staging-pipeline.yaml`
  - [ ] Includes `sudo systemctl restart customer-support-roster-worker.service`
  - [ ] Includes status check: `sudo systemctl is-active customer-support-roster-worker.service`

- [ ] Production pipeline configuration updated: `.github/workflows/prod-pipeline.yaml`
  - [ ] Includes `sudo systemctl stop customer-support-roster-worker.service`
  - [ ] Includes `sudo systemctl start customer-support-roster-worker.service`
  - [ ] Includes status check: `sudo systemctl status customer-support-roster-worker.service`

### Phase 4: Post-Deployment Verification

- [ ] Confirm service is running:
  ```bash
  sudo systemctl is-active customer-support-roster-worker.service
  ```
  Expected: `active`

- [ ] Check service logs for errors:
  ```bash
  sudo journalctl -u customer-support-roster-worker.service -n 50
  ```
  Should show successful startup without errors

- [ ] Verify process is running:
  ```bash
  ps aux | grep customer_support_roaster.worker
  ```
  Should show Python process running

- [ ] Test schedule functionality:
  ```bash
  cd /home/ubuntu/platform-temporal
  . venv/bin/activate
  python -m customer_support_roaster.scheduler trigger
  ```
  Should trigger manual roster sync

- [ ] Monitor logs for activity:
  ```bash
  sudo journalctl -u customer-support-roster-worker.service -f
  ```
  Should show worker processing activities

## Configuration Validation

### Environment Variables (.env)

- [ ] `TEMPORAL_ADDRESS` is set correctly
- [ ] `TEMPORAL_NAMESPACE` matches Temporal configuration
- [ ] `ROSTER_API_URL` is accessible
- [ ] `ROSTER_API_KEY` is valid
- [ ] `ROSTER_GOOGLE_CREDENTIALS_PATH` points to valid credentials file

### Worker Configuration

- [ ] `TASK_QUEUE` = `support-roster-queue`
- [ ] `ENABLE_ROSTER_SCHEDULE` = `True`
- [ ] `ENABLE_SUPPORT_ROSTER_SYNC` = `True`
- [ ] `ROSTER_SYNC_INTERVAL_MINUTES` = 1440 (24 hours)
- [ ] `ROSTER_SCHEDULE_ID` = `customer-support-roster-schedule`

## Service Health Checks

### Immediate Checks (Post-Deployment)

- [ ] Service status is `active (running)`
- [ ] No errors in startup logs
- [ ] Service is listening on correct network interface
- [ ] Temporal connection established successfully

### Operational Checks (Daily)

- [ ] Service continues running (no unexpected restarts)
- [ ] No high CPU/memory usage
- [ ] Schedule executes at expected intervals (every 24 hours)
- [ ] Roster synchronization completes successfully
- [ ] No error accumulation in logs

### Integration Checks (Weekly)

- [ ] CI/CD pipeline restarts service successfully
- [ ] Service recovers after deployment
- [ ] Schedule continues functioning after service restart
- [ ] Workflow executions are recorded in Temporal UI
- [ ] No data loss or synchronization issues

## Troubleshooting Checklist

If issues occur:

- [ ] Check service status:
  ```bash
  sudo systemctl status customer-support-roster-worker.service
  ```

- [ ] Review recent logs:
  ```bash
  sudo journalctl -u customer-support-roster-worker.service -n 100
  ```

- [ ] Verify Temporal connectivity:
  ```bash
  nc -zv <TEMPORAL_HOST> 7233
  ```

- [ ] Test worker manually:
  ```bash
  cd /home/ubuntu/platform-temporal
  . venv/bin/activate
  python -m customer_support_roaster.worker
  ```

- [ ] Check virtual environment:
  ```bash
  /home/ubuntu/platform-temporal/venv/bin/python --version
  ```

- [ ] Verify required packages:
  ```bash
  /home/ubuntu/platform-temporal/venv/bin/pip list | grep temporalio
  ```

## Rollback Procedures

If issues persist:

1. **Stop the service:**
   ```bash
   sudo systemctl stop customer-support-roster-worker.service
   ```

2. **Disable auto-start:**
   ```bash
   sudo systemctl disable customer-support-roster-worker.service
   ```

3. **Restore backup configuration:**
   ```bash
   sudo cp /etc/systemd/system/customer-support-roster-worker.service.backup /etc/systemd/system/customer-support-roster-worker.service
   ```

4. **Reload systemd:**
   ```bash
   sudo systemctl daemon-reload
   ```

5. **Review and fix issues before re-deployment**

## Documentation & Support

- **Main Guide**: `/home/ubuntu/platform-temporal/WORKER_DEPLOYMENT_GUIDE.md`
- **Setup Script**: `/home/ubuntu/platform-temporal/setup-worker-service.sh`
- **Status Script**: `/home/ubuntu/platform-temporal/check-worker-status.sh`
- **Service File**: `/etc/systemd/system/customer-support-roster-worker.service`
- **Configuration**: `/home/ubuntu/platform-temporal/customer_support_roaster/config.py`

## Sign-off

- **Deployed By**: _________________
- **Date**: _________________
- **Environment**: _________________
- **Status**: _________________
- **Notes**: _________________

---

## Related Commands Reference

```bash
# Service Management
sudo systemctl start customer-support-roster-worker.service
sudo systemctl stop customer-support-roster-worker.service
sudo systemctl restart customer-support-roster-worker.service
sudo systemctl status customer-support-roster-worker.service
sudo systemctl enable customer-support-roster-worker.service
sudo systemctl disable customer-support-roster-worker.service

# Logging
sudo journalctl -u customer-support-roster-worker.service -f
sudo journalctl -u customer-support-roster-worker.service -n 100
sudo journalctl -u customer-support-roster-worker.service --since="1 hour ago"

# Schedule Management
cd /home/ubuntu/platform-temporal && . venv/bin/activate
python -m customer_support_roaster.scheduler register
python -m customer_support_roaster.scheduler pause
python -m customer_support_roaster.scheduler resume
python -m customer_support_roaster.scheduler trigger

# Monitoring
ps aux | grep customer_support_roaster.worker
top -p $(pgrep -f customer_support_roaster.worker)
sudo systemctl is-active customer-support-roster-worker.service
```
