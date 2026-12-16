import subprocess
from health import check
try:
    subprocess.run(['ip','netns','exec','osg-protected','python3',
                    '/opt/osg-protected/deploy/relay_health.py'],check=True,timeout=50)
    check('/run/osg-protected/control.sock','/etc/osg-protected/worker.env',attempts=3)
except Exception:
    subprocess.run(['systemctl','restart','osg-protected-turn','osg-protected-worker'],check=True)
    raise
