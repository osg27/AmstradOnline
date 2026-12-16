import re
import subprocess
output = subprocess.check_output(['systemctl','list-units','--all','--plain','--no-legend','osg-core-build-*.service'], text=True)
for line in output.splitlines():
    unit = line.split()[0] if line.split() else ''
    if re.fullmatch(r'osg-core-build-[a-z0-9]+\.service', unit):
        subprocess.run(['systemctl','stop',unit],check=True,timeout=15)
