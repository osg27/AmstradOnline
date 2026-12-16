#!/usr/bin/env bash
# Backward-compatible entry point: native systemd services, no container engine.
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/amstrad-multiplayer}"
exec bash "$APP_DIR/scripts/setup-protected-native.sh"
