#!/bin/bash
#
# Polls origin/main for new commits and runs deploy.sh when found.
# Intended to run as root via the hugo-post-autodeploy systemd timer,
# so that deploy.sh's internal `sudo systemctl ...` calls don't need
# a password (root invoking sudo never prompts).

set -euo pipefail

REPO_DIR="/home/jelly/Documents/hugo_post"
REPO_USER="jelly"
LOCK_FILE="/run/lock/hugo-post-autodeploy.lock"

exec 200>"$LOCK_FILE"
flock -n 200 || { echo "Deploy already in progress, skipping this run."; exit 0; }

cd "$REPO_DIR"

sudo -u "$REPO_USER" git fetch origin main --quiet

LOCAL=$(sudo -u "$REPO_USER" git rev-parse main)
REMOTE=$(sudo -u "$REPO_USER" git rev-parse origin/main)

if [ "$LOCAL" = "$REMOTE" ]; then
    exit 0
fi

echo "New commits on origin/main ($LOCAL -> $REMOTE). Pulling and deploying."

sudo -u "$REPO_USER" git pull --ff-only origin main

scripts/deploy.sh
