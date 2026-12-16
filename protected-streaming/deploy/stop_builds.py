"""Stop only this installer's labelled build containers on deployment/restart."""
import subprocess

result = subprocess.run(['docker', 'ps', '-aq', '--filter', 'label=osg.protected.build=1'],
                        capture_output=True, text=True, check=True)
for identifier in result.stdout.split():
    subprocess.run(['docker', 'rm', '-f', identifier], stdout=subprocess.DEVNULL, check=True)
