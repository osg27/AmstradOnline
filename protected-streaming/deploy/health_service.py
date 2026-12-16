import subprocess
from health import check
from relay_health import check as relay_check

try:
    relay_check()
    check('/run/osg-protected/control.sock', '/etc/osg-protected/worker.env', attempts=3)
except Exception:
    # A restart revokes old sessions and reconciles their runtime containers.
    subprocess.run(['systemctl', 'try-restart', 'osg-protected-turn.service', 'osg-protected-worker.service'], check=True)
