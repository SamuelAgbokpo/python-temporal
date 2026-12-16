#!/bin/bash
# Customer Support Roster Worker Service Monitoring Script
# Provides quick status checks and troubleshooting information

SERVICE_NAME="customer-support-roster-worker.service"
DEPLOY_PATH="/home/ubuntu/platform-temporal"

echo "================================"
echo "Worker Service Monitoring"
echo "================================"
echo ""

# Check service status
echo "1. Service Status:"
echo "---"
systemctl status "$SERVICE_NAME" --no-pager | head -10
echo ""

# Check if service is active
if systemctl is-active --quiet "$SERVICE_NAME"; then
    echo "✓ Service is ACTIVE"
else
    echo "✗ Service is INACTIVE"
fi
echo ""

# Show recent logs
echo "2. Recent Service Logs (last 20 lines):"
echo "---"
sudo journalctl -u "$SERVICE_NAME" -n 20 --no-pager
echo ""

# Check process
echo "3. Process Information:"
echo "---"
if pgrep -f "customer_support_roaster.worker" > /dev/null; then
    echo "✓ Worker process is running"
    ps aux | grep "customer_support_roaster.worker" | grep -v grep
else
    echo "✗ Worker process not found"
fi
echo ""

# Check configuration
echo "4. Configuration Files:"
echo "---"
if [ -f "$DEPLOY_PATH/customer_support_roaster/config.py" ]; then
    echo "✓ Config file exists"
    grep -E "^(TASK_QUEUE|TEMPORAL_ADDRESS|TEMPORAL_NAMESPACE|ROSTER_SCHEDULE_ID|ENABLE_)" \
        "$DEPLOY_PATH/customer_support_roaster/config.py" | sed 's/^/   /'
else
    echo "✗ Config file not found"
fi
echo ""

# Check environment file
echo "5. Environment Variables:"
echo "---"
if [ -f "$DEPLOY_PATH/.env" ]; then
    echo "✓ .env file exists"
    grep -E "^(TEMPORAL_|ROSTER_)" "$DEPLOY_PATH/.env" 2>/dev/null | head -5 | sed 's/^/   /'
else
    echo "⚠ .env file not found (may use defaults)"
fi
echo ""

# Service file location
echo "6. Service File:"
echo "---"
echo "Location: /etc/systemd/system/$SERVICE_NAME"
if [ -f "/etc/systemd/system/$SERVICE_NAME" ]; then
    echo "✓ Service file installed"
    echo ""
    echo "Service Configuration:"
    grep -E "^(Description|ExecStart|Restart|User)" "/etc/systemd/system/$SERVICE_NAME" | sed 's/^/   /'
else
    echo "✗ Service file not installed"
fi
echo ""

echo "================================"
echo "Quick Actions:"
echo "================================"
echo ""
echo "View full logs:"
echo "  sudo journalctl -u $SERVICE_NAME -f"
echo ""
echo "Restart service:"
echo "  sudo systemctl restart $SERVICE_NAME"
echo ""
echo "Stop service:"
echo "  sudo systemctl stop $SERVICE_NAME"
echo ""
echo "Check schedule status:"
echo "  cd $DEPLOY_PATH && . venv/bin/activate && python -m customer_support_roaster.scheduler register"
echo ""
