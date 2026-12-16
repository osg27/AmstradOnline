#!/usr/bin/env bash
# Native systemd services only. Never installs or invokes a container engine.
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/amstrad-multiplayer}"
if [ "$EUID" -ne 0 ]; then exec sudo env APP_DIR="$APP_DIR" bash "$APP_DIR/scripts/setup-protected-native.sh"; fi
case "$(uname -m)" in x86_64) ;; *) echo 'Native streaming requires Linux x86-64'; exit 1;; esac
exec 9>/run/lock/osg-protected-setup.lock
flock -n 9 || { echo 'Streaming setup is already running'; exit 1; }
export DEBIAN_FRONTEND=noninteractive
# Installing the relay package must not start its stock public service. An
# existing operator-managed coturn installation is left alone.
mask_coturn=0
if ! dpkg-query -W -f='${Status}' coturn 2>/dev/null | grep -q 'install ok installed'; then
  systemctl mask --runtime coturn.service
  mask_coturn=1
  trap 'if [ "$mask_coturn" = 1 ]; then systemctl unmask --runtime coturn.service; fi' EXIT
fi
apt-get update -qq
apt-get install -y --no-install-recommends python3 python3-venv python3-gi curl ca-certificates git build-essential cmake pkg-config zlib1g-dev libpng-dev nasm libasound2-dev libgl-dev libglu1-mesa-dev iptables iproute2 coturn gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gir1.2-gst-plugins-bad-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-nice
if [ "$mask_coturn" = 1 ]; then
  systemctl disable --now coturn.service
  systemctl unmask --runtime coturn.service
  mask_coturn=0
fi
getent group osg-stream >/dev/null || groupadd --system osg-stream
for account in osg-emulator osg-media osg-relay osg-build; do
  getent group "$account" >/dev/null || groupadd --system "$account"
  id "$account" >/dev/null 2>&1 || useradd --system --gid "$account" --no-create-home --shell /usr/sbin/nologin "$account"
done
# Replace only the protected services. Website services remain running.
systemctl stop osg-protected-core-install.service osg-protected-health.timer osg-protected-worker.service osg-protected-turn.service 2>/dev/null || true
base=/opt/osg-protected
install -d -m 755 "$base" "$base/deploy" "$base/controller/app/protected" "$base/controller/worker" "$base/media/app/protected" "$base/media/worker" "$base/bin" "$base/protected-streaming"
cp "$APP_DIR"/protected-streaming/deploy/*.py "$base/deploy/"
cp "$APP_DIR"/protected-streaming/worker/*.py "$base/controller/worker/"
cp "$APP_DIR"/backend/app/protected/*.py "$base/controller/app/protected/"
cp "$APP_DIR"/protected-streaming/worker/media.py "$base/media/worker/"
cp "$APP_DIR"/protected-streaming/worker/bootstrap.py "$base/media/bootstrap.py"
cp "$APP_DIR"/backend/app/protected/protocol.py "$base/media/app/protected/"
cp "$APP_DIR"/protected-streaming/core-sources.json "$base/protected-streaming/"
python3 -m venv "$base/venv"
"$base/venv/bin/pip" install --disable-pip-version-check fastapi==0.115.0 uvicorn==0.30.6 pydantic==2.9.2
cmake -S "$APP_DIR/protected-streaming/native" -B "$base/build" -DBUILD_TESTING=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build "$base/build" -j2
install -m 755 "$base/build/osg-runner" "$base/bin/osg-runner"
public_ip="${PROTECTED_PUBLIC_IP:-$(curl -4 --fail --silent --show-error --max-time 10 https://api.ipify.org || true)}"
if [ -z "$public_ip" ] && [ -f /etc/osg-protected/managed.json ]; then
  public_ip="$(python3 -c 'import json; print(json.load(open("/etc/osg-protected/managed.json"))["public_ip"])')"
fi
api_user=""
for unit in amstrad-backend.service amstrad.service; do
  candidate="$(systemctl show "$unit" -p User --value 2>/dev/null || true)"
  if [ -n "$candidate" ]; then api_user="$candidate"; break; fi
done
if [ -n "$api_user" ]; then api_gid="$(id -g "$api_user")"; else api_gid="$(stat -c %g "$APP_DIR")"; fi
python3 "$base/deploy/native_configure.py" --app-dir "$APP_DIR" --public-ip "$public_ip" --api-gid "$api_gid"
python3 "$base/deploy/native_units.py"
systemctl daemon-reload
python3 "$base/deploy/native_stop_builds.py"
python3 "$base/deploy/native_cleanup.py"
systemctl enable osg-protected-network.service osg-protected-turn.service osg-protected-worker.service osg-protected-health.timer
systemctl restart osg-protected-network.service
systemctl restart osg-protected-turn.service
ip netns exec osg-protected python3 "$base/deploy/relay_health.py"
python3 "$base/deploy/native_preflight.py"
python3 "$base/deploy/native_install.py" --phase priority
systemctl restart osg-protected-worker.service
python3 "$base/deploy/health.py" /run/osg-protected/control.sock /etc/osg-protected/worker.env
python3 - "$base" <<'PY'
import sys
sys.path.insert(0, sys.argv[1] + '/deploy')
from configure import update_env
update_env('/etc/osg-protected/worker.env', {'PROTECTED_ISOLATION_ATTESTED': '1'})
PY
systemctl restart osg-protected-worker.service
python3 "$base/deploy/health.py" /run/osg-protected/control.sock /etc/osg-protected/worker.env
systemctl start osg-protected-health.timer
systemctl start --no-block osg-protected-core-install.service
if command -v ufw >/dev/null && ufw status | grep -q 'Status: active'; then ufw allow 49160:49179/udp comment 'OSG protected gameplay'; fi
echo 'Native protected streaming ready. Open Admin -> Developer Portal.'
