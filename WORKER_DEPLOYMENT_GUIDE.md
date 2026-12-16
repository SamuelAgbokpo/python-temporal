# Customer Support Roster Worker Deployment Guide

This guide outlines the steps to deploy and configure the Customer Support Roster Worker as a persistent systemd service.

## Overview

The Customer Support Roster Worker (`python -m customer_support_roaster.worker`) is a Temporal worker that processes roster synchronization tasks. It listens to the `support-roster-queue` task queue and executes workflows for synchronizing customer support rosters every 24 hours.

## Components

1. **Worker Service**: `customer-support-roster-worker.service` - Runs the worker as a background service
2. **Scheduler**: Registers and manages the 24-hour roster synchronization schedule
3. **Configuration**: Environment variables and Temporal server connection settings

## Prerequisites

- Python 3.11+
- Virtual environment set up at `/home/ubuntu/platform-temporal/venv`
- Temporal server running and accessible at the configured `TEMPORAL_ADDRESS`
- Sudo access on the deployment server
- Repository cloned to `/home/ubuntu/platform-temporal`

## Deployment Steps

### Step 1: Install Systemd Service File

Copy the service file to the systemd directory:

```bash
sudo cp /home/ubuntu/platform-temporal/.github/customer-support-roster-worker.service /etc/systemd/system/
```

### Step 2: Reload Systemd Daemon

```bash
sudo systemctl daemon-reload
```

### Step 3: Enable Service for Auto-Start

```bash
sudo systemctl enable customer-support-roster-worker.service
```

### Step 4: Start the Worker Service

```bash
sudo systemctl start customer-support-roster-worker.service
```

### Step 5: Verify Service Status

```bash
sudo systemctl status customer-support-roster-worker.service
```

You should see output indicating the service is `active (running)`.

### Step 6: Register the Schedule

After the worker is running, register the roster synchronization schedule:

```bash
cd /home/ubuntu/platform-temporal
. venv/bin/activate
python -m customer_support_roaster.scheduler register
```

This registers a schedule with ID `customer-support-roster-schedule` configured to execute every 24 hours.

## Service Configuration

The systemd service file (`customer-support-roster-worker.service`) includes:

- **User**: ubuntu (runs as ubuntu user)
- **Working Directory**: `/home/ubuntu/platform-temporal`
- **Restart Policy**: Always restart with 10-second delay between restarts
- **Logging**: Journalctl logging with identifier `customer-support-roster-worker`
- **Dependencies**: Starts after network is available and optionally after Temporal service

## Configuration Files

### Environment Configuration

The worker reads configuration from `customer_support_roaster/config.py`:

- `TEMPORAL_ADDRESS`: Temporal server address (default: `localhost:7233`)
- `TEMPORAL_NAMESPACE`: Temporal namespace (default: `default`)
- `TASK_QUEUE`: Task queue name (`support-roster-queue`)
- `ROSTER_SYNC_INTERVAL_MINUTES`: Sync interval (default: 24 hours = 1440 minutes)
- `ENABLE_ROSTER_SCHEDULE`: Enable schedule feature (default: `True`)
- `ENABLE_SUPPORT_ROSTER_SYNC`: Enable roster sync (default: `True`)
- `ROSTER_SCHEDULE_ID`: Schedule identifier (`customer-support-roster-schedule`)

### Environment Variables (.env)

Create or update `.env` file in the project root with:

```
TEMPORAL_ADDRESS=<temporal-server-host:port>
TEMPORAL_NAMESPACE=default
ROSTER_API_URL=http://localhost:8000/api/roster/sync
ROSTER_API_KEY=<your-api-key>
ROSTER_GOOGLE_CREDENTIALS_PATH=<path-to-google-credentials.json>
```

## Service Management

### View Service Logs

```bash
# Real-time logs
sudo journalctl -u customer-support-roster-worker.service -f

# Last 100 lines
sudo journalctl -u customer-support-roster-worker.service -n 100

# Logs since last 1 hour
sudo journalctl -u customer-support-roster-worker.service --since="1 hour ago"
```

### Stop the Service

```bash
sudo systemctl stop customer-support-roster-worker.service
```

### Restart the Service

```bash
sudo systemctl restart customer-support-roster-worker.service
```

### Schedule Management

#### Pause the Schedule

```bash
cd /home/ubuntu/platform-temporal
. venv/bin/activate
python -m customer_support_roaster.scheduler pause
```

#### Resume the Schedule

```bash
cd /home/ubuntu/platform-temporal
. venv/bin/activate
python -m customer_support_roaster.scheduler resume
```

#### Trigger Manual Sync

```bash
cd /home/ubuntu/platform-temporal
. venv/bin/activate
python -m customer_support_roaster.scheduler trigger
```

## CI/CD Integration

The worker service is integrated into the CI/CD pipelines:

- **dev-pipeline.yaml**: Restarts `customer-support-roster-worker.service` on dev deployments
- **staging-pipeline.yaml**: Restarts `customer-support-roster-worker.service` on staging deployments
- **prod-pipeline.yaml**: Stops and starts `customer-support-roster-worker.service` on production deployments

Each pipeline includes health checks using `sudo systemctl is-active` or `sudo systemctl status`.

## Troubleshooting

### Service Fails to Start

1. Check logs:
   ```bash
   sudo journalctl -u customer-support-roster-worker.service -n 50
   ```

2. Verify virtual environment:
   ```bash
   ls -la /home/ubuntu/platform-temporal/venv/bin/python
   ```

3. Test worker manually:
   ```bash
   cd /home/ubuntu/platform-temporal
   . venv/bin/activate
   python -m customer_support_roaster.worker
   ```

### Schedule Not Running

1. Verify schedule registration:
   ```bash
   cd /home/ubuntu/platform-temporal
   . venv/bin/activate
   python -m customer_support_roaster.scheduler register
   ```

2. Check Temporal server connectivity:
   ```bash
   cd /home/ubuntu/platform-temporal
   . venv/bin/activate
   python -c "import asyncio; from temporalio.client import Client; print(asyncio.run(Client.connect('localhost:7233')))"
   ```

### Worker Not Processing Tasks

1. Verify task queue name matches configuration (`support-roster-queue`)
2. Check worker status:
   ```bash
   sudo systemctl status customer-support-roster-worker.service
   ```

3. Review worker logs for errors:
   ```bash
   sudo journalctl -u customer-support-roster-worker.service -n 100
   ```

## Monitoring

### Service Status Check

```bash
sudo systemctl is-active customer-support-roster-worker.service
```

### Process Monitoring

```bash
ps aux | grep "customer_support_roaster.worker"
```

### Resource Usage

```bash
top -p $(pgrep -f customer_support_roaster.worker)
```

## Backup and Recovery

### Service File Backup

```bash
sudo cp /etc/systemd/system/customer-support-roster-worker.service /etc/systemd/system/customer-support-roster-worker.service.backup
```

### Recovery Steps

If the service needs to be recovered:

1. Restore from backup:
   ```bash
   sudo cp /etc/systemd/system/customer-support-roster-worker.service.backup /etc/systemd/system/customer-support-roster-worker.service
   ```

2. Reload systemd:
   ```bash
   sudo systemctl daemon-reload
   ```

3. Restart service:
   ```bash
   sudo systemctl restart customer-support-roster-worker.service
   ```

## Security Considerations

- Service runs with `ubuntu` user privileges
- Environment variables containing sensitive data (API keys, credentials) should be stored securely
- Use `.env` file with appropriate permissions (mode 600)
- Restrict service file access on production systems
- Enable systemd security features if needed (ReadOnlyPaths, NoNewPrivileges, etc.)

## Related Documentation

- [Temporal Worker Documentation](https://docs.temporal.io/workers)
- [Customer Support Roaster Module](../customer_support_roaster/README.md)
- [Systemd Service Documentation](https://www.freedesktop.org/software/systemd/man/systemd.service.html)
