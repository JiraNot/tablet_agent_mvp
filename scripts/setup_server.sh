#!/usr/bin/env bash
set -euo pipefail

# Setup script for OmniDev Studio Server Bridge on Linux / WSL2 (Ubuntu/Debian)
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BRIDGE_HOME="${TABLET_AGENT_HOME:-$HOME/tablet-agent}"
PORT="${TABLET_AGENT_PORT:-8765}"
INSTALL_SERVICE="${1:-}"

echo "==> Installing base dependencies (git, python3, curl)..."
sudo apt-get update -y
sudo apt-get install -y git python3 python3-pip curl ca-certificates

if ! command -v node >/dev/null 2>&1; then
  echo "==> Installing Node.js 22 LTS..."
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi

echo "==> Checking AI CLIs (Codex / Claude)..."
if ! command -v codex >/dev/null 2>&1; then
  echo "    Installing @openai/codex globally..."
  npm install -g @openai/codex || true
fi
if ! command -v claude >/dev/null 2>&1; then
  echo "    Installing @anthropic-ai/claude-code globally..."
  npm install -g @anthropic-ai/claude-code || true
fi

mkdir -p "$BRIDGE_HOME/workspaces"

if [ "$INSTALL_SERVICE" = "--install-service" ]; then
  UNIT_DIR="$HOME/.config/systemd/user"
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT_DIR/omnidev-bridge.service" <<EOF
[Unit]
Description=OmniDev Studio Server Bridge
After=network.target

[Service]
Type=simple
Environment=TABLET_AGENT_HOME=$BRIDGE_HOME
Environment=TABLET_AGENT_PORT=$PORT
ExecStart=/usr/bin/python3 $REPO_DIR/bridge/server.py
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now omnidev-bridge.service || true
  echo "==> Installed systemd user service: omnidev-bridge.service"
fi

echo ""
echo "==> Setup complete!"
echo "    1. Authenticate your CLIs if needed: 'codex login' / 'claude'"
echo "    2. Start the server bridge (loopback only):"
echo "       TABLET_AGENT_HOME=\"$BRIDGE_HOME\" TABLET_AGENT_PORT=\"$PORT\" python3 \"$REPO_DIR/bridge/server.py\""
echo "       (Or re-run with '--install-service' if systemd is enabled in WSL2)"
echo "    3. Point cloudflared ingress to http://127.0.0.1:$PORT (protect with Cloudflare Access)."
echo "    4. Open the tunnel URL in any browser (Web UI) or paste it + Device Token into the Android APK."
