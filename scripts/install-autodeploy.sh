#!/bin/bash
#
# Installs the auto-deploy poller: a systemd timer that checks
# origin/main every 3 minutes and runs deploy.sh when new commits
# are found. Run with sudo from the repo root.

set -euo pipefail

if [ "$EUID" -ne 0 ]; then
    echo "This script needs sudo privileges to install systemd units."
    echo "Please run: sudo scripts/install-autodeploy.sh"
    exit 1
fi

echo "Installing hugo-post-autodeploy service and timer..."
cp config/hugo-post-autodeploy.service /etc/systemd/system/
cp config/hugo-post-autodeploy.timer /etc/systemd/system/

systemctl daemon-reload
systemctl enable --now hugo-post-autodeploy.timer

echo "Installed and started."
echo "To check status: systemctl status hugo-post-autodeploy.timer"
echo "To trigger a run immediately: systemctl start hugo-post-autodeploy.service"
echo "To view logs: journalctl -u hugo-post-autodeploy -f"
