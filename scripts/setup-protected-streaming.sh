#!/usr/bin/env bash
# Called by deploy-vps.sh. Repeatable; private data is never removed.
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/amstrad-multiplayer}"
if [ "$EUID" -ne 0 ]; then
  exec sudo env APP_DIR="$APP_DIR" bash "$APP_DIR/scripts/setup-protected-streaming.sh"
fi
case "$(uname -m)" in x86_64) ;; *) echo 'Native streaming currently requires a Linux x86-64 host'; exit 1;; esac
command -v apt-get >/dev/null || { echo 'Automated streaming setup requires Debian/Ubuntu'; exit 1; }
exec 9>/run/lock/osg-protected-setup.lock
flock -n 9 || { echo 'Protected streaming setup is already running'; exit 1; }

export DEBIAN_FRONTEND=noninteractive
packages=(python3 curl ca-certificates iptables iproute2)
apt-get update -qq
apt-get install -y --no-install-recommends "${packages[@]}"
# A Docker client (or a compatibility wrapper) does not imply that the native
# engine is installed. Refresh units first, then install the missing daemon.
systemctl daemon-reload
if [ "$(systemctl show docker.service -p LoadState --value)" = "not-found" ]; then
  engine_package=docker.io
  if dpkg-query -W -f='${Status}' docker-ce 2>/dev/null | grep -q 'install ok installed'; then
    engine_package=docker-ce
  fi
  apt-get install -y --reinstall --no-install-recommends "$engine_package"
  systemctl daemon-reload
fi
systemctl enable --now docker.service
# All protected containers must use this VPS, never a saved remote CLI context.
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH
export DOCKER_HOST=unix:///var/run/docker.sock
docker info >/dev/null || { echo 'Local Docker Engine failed to start; protected setup stopped'; exit 1; }
docker info --format '{{json .SecurityOptions}}' | grep -q seccomp || { echo 'Docker seccomp is required'; exit 1; }
systemctl stop osg-protected-core-install.service 2>/dev/null || true
systemctl stop osg-protected-health.timer osg-protected-worker.service 2>/dev/null || true
python3 "$APP_DIR/protected-streaming/deploy/stop_builds.py"

public_ip="${PROTECTED_PUBLIC_IP:-}"
if [ -z "$public_ip" ]; then
  public_ip="$(curl -4 --fail --silent --show-error --max-time 10 https://api.ipify.org || true)"
  if [ -z "$public_ip" ] && [ -f /etc/osg-protected/managed.json ]; then
    public_ip="$(python3 -c 'import json; print(json.load(open("/etc/osg-protected/managed.json"))["public_ip"])')"
  fi
fi
api_user=""
for unit in amstrad-backend.service amstrad.service; do
  candidate="$(systemctl show "$unit" -p User --value 2>/dev/null || true)"
  if [ -n "$candidate" ]; then api_user="$candidate"; break; fi
done
if [ -n "$api_user" ]; then api_gid="$(id -g "$api_user")"; else api_gid="$(stat -c %g "$APP_DIR")"; fi
python3 "$APP_DIR/protected-streaming/deploy/configure.py" --app-dir "$APP_DIR" --public-ip "$public_ip" --api-gid "$api_gid"
python3 "$APP_DIR/protected-streaming/deploy/units.py" --app-dir "$APP_DIR"

cd "$APP_DIR"
for image in runner media worker turn core-builder; do
  docker build -f "protected-streaming/Dockerfile.$image" -t "osg-protected-$image:dev" .
done
# This runs actual pinned cores with original homebrew fixtures, including native
# frames, audio, input/CPU execution and independent timeout enforcement.
python3 "$APP_DIR/protected-streaming/deploy/install_cores.py" --app-dir "$APP_DIR" --phase priority

systemctl daemon-reload
systemctl enable osg-protected-network.service osg-protected-worker.service osg-protected-health.timer
systemctl restart osg-protected-network.service
if python3 -c 'import json; raise SystemExit(not json.load(open("/etc/osg-protected/managed.json"))["managed_turn"])'; then
  systemctl enable osg-protected-turn.service
  systemctl restart osg-protected-turn.service
else
  systemctl disable --now osg-protected-turn.service 2>/dev/null || true
fi
python3 "$APP_DIR/protected-streaming/deploy/relay_health.py" /etc/osg-protected
systemctl restart osg-protected-worker.service
python3 "$APP_DIR/protected-streaming/deploy/health.py" /run/osg-protected/control.sock /etc/osg-protected/worker.env

# Set admission only after bridge, mandatory drop policy, native qualification,
# controller authentication and service health have been verified.
python3 - "$APP_DIR" <<'PY'
import sys
sys.path.insert(0, sys.argv[1] + '/protected-streaming/deploy')
from configure import update_env
update_env('/etc/osg-protected/worker.env', {'PROTECTED_ISOLATION_ATTESTED': '1'})
PY
systemctl restart osg-protected-worker.service
python3 "$APP_DIR/protected-streaming/deploy/health.py" /run/osg-protected/control.sock /etc/osg-protected/worker.env
systemctl start osg-protected-health.timer
# Less frequently used cores build in a managed, low-priority, limited container.
# Their compatibility/BIOS gates remain closed until their tests pass.
systemctl start --no-block osg-protected-core-install.service
if command -v ufw >/dev/null && ufw status | grep -q 'Status: active'; then
  ufw allow 49160:49179/udp comment 'OSG protected media relay'
fi
echo 'Protected streaming ready for admin testing. Open Admin dashboard -> Developer Portal.'
echo 'Private storage and credentials persist under /var/lib/osg-protected and /etc/osg-protected.'
