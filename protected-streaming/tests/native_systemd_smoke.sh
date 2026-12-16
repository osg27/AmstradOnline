#!/usr/bin/env bash
# Run only inside the disposable local systemd CI host, never on production.
set -euo pipefail
test -d /repo/protected-streaming
base=/opt/osg-protected
groupadd -f osg-stream
for account in osg-emulator osg-media osg-relay osg-build; do
  getent group "$account" >/dev/null || groupadd --system "$account"
  id "$account" >/dev/null 2>&1 || useradd --system --gid "$account" --no-create-home "$account"
done
mkdir -p "$base"/{deploy,bin,controller/app/protected,controller/worker,media/app/protected,media/worker,protected-streaming} /fixture-app/backend
cp /repo/protected-streaming/deploy/*.py "$base/deploy/"
cp /repo/protected-streaming/worker/*.py "$base/controller/worker/"
cp /repo/backend/app/protected/*.py "$base/controller/app/protected/"
cp /repo/protected-streaming/worker/media.py "$base/media/worker/"
cp /repo/protected-streaming/worker/bootstrap.py "$base/media/"
cp /repo/backend/app/protected/protocol.py "$base/media/app/protected/"
cp /repo/protected-streaming/core-sources.json "$base/protected-streaming/"
cmake -S /repo/protected-streaming/native -B "$base/build" -DBUILD_TESTING=ON -DCMAKE_BUILD_TYPE=Release >/dev/null
cmake --build "$base/build" -j2 >/dev/null
cp "$base/build/osg-runner" "$base/bin/"
python3 "$base/deploy/native_configure.py" --app-dir /fixture-app --public-ip 8.8.8.8 --api-gid 0
python3 "$base/deploy/native_units.py"
python3 -m venv "$base/venv"
"$base/venv/bin/pip" install --quiet fastapi==0.115.0 uvicorn==0.30.6 pydantic==2.9.2
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/osg-protected-{network,turn,worker,health,core-install}.service
systemctl start osg-protected-network
systemctl start osg-protected-turn
ip netns exec osg-protected python3 "$base/deploy/relay_health.py"
python3 "$base/deploy/native_preflight.py"
PYTHONPATH="$base/controller:$base/deploy" python3 - <<'PY'
from pathlib import Path
from qualify import qualify
for system, core in [('nes','fceumm'),('cpc','cap32')]:
    bios=Path('/var/lib/osg-protected/bios')/system
    bios.mkdir(exist_ok=True)
    result=qualify(system,Path('/built')/(core+'_libretro.so'),bios,
                   '/var/lib/osg-protected/reports','/var/lib/osg-protected/state',native=True)
    print(system,result,flush=True)
    assert result['passed'], result
PY
echo 'PASS actual native services, relay authentication, mount/network isolation and CPC/NES native qualification'
