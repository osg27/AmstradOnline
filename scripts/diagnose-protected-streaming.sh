#!/usr/bin/env bash
# Read-only diagnostics for protected streaming. Run on the VPS:
#   sudo bash scripts/diagnose-protected-streaming.sh
# Prints no secrets. Paste the whole output when reporting a problem.
set -uo pipefail
[ "$EUID" -eq 0 ] || exec sudo bash "$0" "$@"
hr() { printf '\n===== %s =====\n' "$1"; }
hr "Services"
for u in osg-protected-network osg-protected-turn osg-protected-worker; do
  printf '%-28s %s\n' "$u" "$(systemctl is-active $u.service 2>&1)"
done
systemctl list-units --all --plain --no-legend 'osg-run-*' 'osg-media-*' 2>/dev/null
hr "Docker (should be inactive / absent)"
systemctl is-active docker 2>&1 || true
hr "Installed cores"
ls -l /var/lib/osg-protected/cores 2>/dev/null | head -30
hr "Core qualification (system: available / reason)"
python3 - <<'PY'
import http.client, json, socket
env = dict(l.strip().split('=', 1) for l in open('/etc/osg-protected/worker.env') if '=' in l and not l.startswith('#'))
class C(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(20); self.sock.connect('/run/osg-protected/control.sock')
def get(path):
    c = C('x'); c.request('GET', path, headers={'Authorization': 'Bearer ' + env['PROTECTED_WORKER_TOKEN']})
    return json.loads(c.getresponse().read())
try:
    for c in get('/cores')['cores']:
        print(f"{c['system']:14} {'READY' if c['available'] else 'no':6} {c['reason']}")
    print('\nActive sessions:')
    print(json.dumps(get('/sessions'), indent=1))
except Exception as e:
    print('worker API unreachable:', type(e).__name__, e)
PY
hr "Worker log (last 40 lines)"
journalctl -u osg-protected-worker -n 40 --no-pager 2>&1 | cut -c1-220
hr "TURN relay"
journalctl -u osg-protected-turn -n 15 --no-pager 2>&1 | cut -c1-200
ip netns exec osg-protected python3 /opt/osg-protected/deploy/relay_health.py 2>&1 | tail -3
hr "Gameplay UDP ports"
ufw status 2>/dev/null | grep -i "4916\|3478\|5349" || echo "(no matching ufw rules)"
echo
echo "While a game is open in the browser, expand 'Diagnostics (administrators)' under the player and paste that JSON too."
