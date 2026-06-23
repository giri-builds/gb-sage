#!/bin/bash
# Daily wrapper invoked by launchd at 06:00. See launchd/com.giri.sage.newsletter.plist.
#
# launchd does NOT inherit your shell environment or ~/.zshrc, so we set PATH
# explicitly and source .env from the project directory. Stdout/stderr are
# captured by launchd to ~/Library/Logs/sage/.

set -euo pipefail

PROJECT_DIR="/Users/1067761/giri-builds/gb-sage"
cd "$PROJECT_DIR"

# Tools live in Homebrew + the user-local uv install. Keep this list tight —
# each entry is one launchd-known location.
export PATH="/opt/homebrew/bin:/usr/local/bin:/Users/1067761/.local/bin:/usr/bin:/bin"

# Load project environment (Gmail query, Ollama URL, Qdrant URL, OTel endpoint).
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . .env
  set +a
fi

echo "===================="
echo "$(date '+%Y-%m-%dT%H:%M:%S%z')  sage agent daily run starting"
echo "===================="

# Soft-skip if Gmail OAuth hasn't been bootstrapped yet. Without this, every
# daily run before `sage agent auth` would log a FileNotFoundError to
# ~/Library/Logs/sage/agent.err. Skipping with exit 0 keeps the error log
# clean. Once you run `sage agent auth`, this guard passes and the agent runs.
if [ ! -f "$PROJECT_DIR/secrets/credentials.json" ] || [ ! -f "$PROJECT_DIR/secrets/token.json" ]; then
  echo "Gmail OAuth not yet configured (missing secrets/credentials.json or secrets/token.json)."
  echo "Run \`uv run sage agent auth\` to set up. Skipping today's run."
  exit 0
fi

# Run the agent. --since matches the launchd cadence (daily). --max keeps a
# single bad day from blowing the budget. Failures bubble up to launchd, which
# logs them to ~/Library/Logs/sage/agent.err.
exec /Users/1067761/.local/bin/uv run sage agent run --since 1d --max 100
