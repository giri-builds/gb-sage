#!/bin/bash
# Convenience installer for the launchd job.
#
# Usage:
#   bash launchd/install.sh           # load and verify
#   bash launchd/install.sh uninstall # unload and remove
#
# This script is idempotent: re-running it reloads the plist with any edits.

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST_NAME="com.giri.sage.newsletter.plist"
SRC_PLIST="$PROJECT_DIR/launchd/$PLIST_NAME"
DEST_PLIST="$HOME/Library/LaunchAgents/$PLIST_NAME"
LOG_DIR="$HOME/Library/Logs/sage"

if [ "${1:-}" = "uninstall" ]; then
    if [ -f "$DEST_PLIST" ]; then
        launchctl unload "$DEST_PLIST" 2>/dev/null || true
        rm -f "$DEST_PLIST"
        echo "Uninstalled $PLIST_NAME"
    else
        echo "Not installed."
    fi
    exit 0
fi

mkdir -p "$LOG_DIR"
mkdir -p "$(dirname "$DEST_PLIST")"
chmod +x "$PROJECT_DIR/launchd/sage-agent-daily.sh"

# Reload if already present so plist edits take effect.
if [ -f "$DEST_PLIST" ]; then
    launchctl unload "$DEST_PLIST" 2>/dev/null || true
fi

cp "$SRC_PLIST" "$DEST_PLIST"
launchctl load "$DEST_PLIST"

echo
echo "Installed: $DEST_PLIST"
echo "Logs:      $LOG_DIR/agent.log (stdout) + agent.err (stderr)"
echo
echo "Verify:"
echo "  launchctl list | grep sage"
echo
echo "Trigger immediately (don't wait for 06:00):"
echo "  launchctl start com.giri.sage.newsletter"
echo
echo "Watch logs:"
echo "  tail -f $LOG_DIR/agent.log"
