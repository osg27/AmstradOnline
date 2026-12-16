#!/usr/bin/env bash
# Disposable local CI only: allow the synthetic receiver's private test IP.
set -euo pipefail
test -d /repo/protected-streaming
cp /etc/osg-protected/turnserver.conf /tmp/original-turn.conf
restore() { cp /tmp/original-turn.conf /etc/osg-protected/turnserver.conf; systemctl restart osg-protected-turn; }
trap restore EXIT
python3 - <<'PY'
from pathlib import Path
p=Path('/etc/osg-protected/turnserver.conf')
p.write_text('\n'.join(line for line in p.read_text().splitlines() if not line.startswith(('external-ip=','denied-peer-ip=')))+'\n')
PY
relay_uid="$(id -u osg-relay)"
for receiver in $(hostname -I); do
  ip netns exec osg-protected iptables -I OUTPUT 2 -m owner --uid-owner "$relay_uid" -d "$receiver" -p udp -j ACCEPT
done
systemctl restart osg-protected-turn
cp /repo/protected-streaming/worker/native.py /opt/osg-protected/controller/worker/
if [ "${OSG_CI_DEBUG:-0}" = 1 ]; then
  python3 - <<'PY'
from pathlib import Path
p=Path('/opt/osg-protected/controller/worker/native.py')
p.write_text(p.read_text().replace("'StandardError': 'null'", "'StandardError': 'journal'"))
p=Path('/opt/osg-protected/media/bootstrap.py')
p.write_text(p.read_text().replace("runpy.run_module", "os.environ['GST_DEBUG']='webrtc*:6,nice*:6'\nrunpy.run_module"))
PY
fi
python3 /repo/protected-streaming/tests/native_webrtc_smoke.py
