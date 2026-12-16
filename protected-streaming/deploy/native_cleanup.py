"""Reap only this feature's transient session units after controller death."""
import re
import subprocess
names = subprocess.check_output(['systemctl','list-units','--all','--plain','--no-legend',
                                 'osg-run-*.service','osg-media-*.service'], text=True)
for line in names.splitlines():
    unit = line.split()[0] if line.split() else ''
    if re.fullmatch(r'osg-(run|media)-[a-f0-9]{32}\.service', unit):
        subprocess.run(['systemctl','stop',unit], check=True, timeout=15)
