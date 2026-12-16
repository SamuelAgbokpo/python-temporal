#!/bin/bash
# Customer Support Roster Worker Deployment Script
# This script automates the setup and deployment of the worker service

set -e

echo "================================"
echo "Customer Support Roster Worker"
echo "Deployment Setup Script"
echo "================================"
echo ""

# Check if running as root or with sudo
if [[ $EUID -ne 0 ]]; then
   echo "This script must be run with sudo privileges"
   exit 1
fi

DEPLOY_PATH="/home/ubuntu/platform-temporal"
SERVICE_NAME="customer-support-roster-worker.service"
SERVICE_SOURCE="$DEPLOY_PATH/.github/$SERVICE_NAME"
SERVICE_DEST="/etc/systemd/system/$SERVICE_NAME"

# Step 1: Verify deployment directory
echo "[1/6] Verifying deployment directory..."
if [ ! -d "$DEPLOY_PATH" ]; then
    echo "Error: Deployment directory not found: $DEPLOY_PATH"
    exit 1
fi
echo "✓ Deployment directory found"
echo ""

# Step 2: Verify virtual environment
echo "[2/6] Verifying virtual environment..."
if [ ! -f "$DEPLOY_PATH/venv/bin/python" ]; then
    echo "Error: Virtual environment not found at $DEPLOY_PATH/venv"
    exit 1
fi
echo "✓ Virtual environment found"
echo ""

# Step 3: Verify service file
echo "[3/6] Verifying service file..."
if [ ! -f "$SERVICE_SOURCE" ]; then
    echo "Error: Service file not found at $SERVICE_SOURCE"
    exit 1
fi
echo "✓ Service file found"
echo ""

# Step 4: Install service file
echo "[4/6] Installing systemd service..."
cp "$SERVICE_SOURCE" "$SERVICE_DEST"
echo "✓ Service file installed to $SERVICE_DEST"
echo ""

# Step 5: Reload systemd and enable service
echo "[5/6] Configuring systemd..."
systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
echo "✓ Service enabled for auto-start"
echo ""

# Step 6: Start service
echo "[6/6] Starting service..."
systemctl start "$SERVICE_NAME"
sleep 2

if systemctl is-active --quiet "$SERVICE_NAME"; then
    echo "✓ Service started successfully"
else
    echo "✗ Service failed to start. Check logs:"
    systemctl status "$SERVICE_NAME"
    exit 1
fi
echo ""

echo "================================"
echo "Setup Complete!"
echo "================================"
echo ""
echo "Service Status:"
systemctl status "$SERVICE_NAME" --no-pager
echo ""
echo "Next Steps:"
echo "1. Register the schedule:"
echo "   cd $DEPLOY_PATH"
echo "   . venv/bin/activate"
echo "   python -m customer_support_roaster.scheduler register"
echo ""
echo "2. View service logs:"
echo "   sudo journalctl -u $SERVICE_NAME -f"
echo ""
echo "3. Check service status anytime:"
echo "   sudo systemctl status $SERVICE_NAME"
echo ""
