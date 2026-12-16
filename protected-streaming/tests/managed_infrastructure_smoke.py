"""Local Linux/Docker fixture for generated relay config and Unix worker control."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import uuid
sys.path.insert(0, '/deploy')
from configure import configure
from health import check

root = Path('/var/lib/osg-managed-config-test')
root.mkdir(parents=True, exist_ok=True)
app = root / 'app'; app.mkdir(exist_ok=True)
for directory in ('runtime',):
    (root / directory).mkdir(exist_ok=True, mode=0o750)
config, data = root / 'config', root / 'data'
network = 'osg-managed-test-' + uuid.uuid4().hex[:8]
turn_name = network + '-turn'; worker_name = network + '-worker'
def docker(*args, **kwargs):
    return subprocess.run(['docker', *args], check=True, text=True, capture_output=True, timeout=20, **kwargs)

try:
    shutil.copyfile('/deploy/relay_health.py', root / 'relay_health.py')
    state = configure(config, data, app, '8.8.8.8', 0)
    core = data / 'cores/fceumm_libretro.so'
    shutil.copyfile('/built/fceumm_libretro.so', core)
    bios = data / 'bios/nes'; bios.mkdir(exist_ok=True, mode=0o755)
    (config / 'cores.json').write_text(json.dumps({'nes': {
        'library': core.name, 'sha256': hashlib.sha256(core.read_bytes()).hexdigest(),
        'compatibility_tested': True, 'security_tested': True, 'commercial_use_approved': True,
        'bios_use_approved': True, 'bios_sha256': {}, 'reviewer': 'local original fixture',
        'evidence': 'Real FCEUmm generated-ROM qualification passed locally',
    }}))
    docker('network', 'create', '--internal', '--subnet', state['network_cidr'], network)
    docker('run', '-d', '--name', turn_name, '--network', network, '--ip', '172.31.240.2',
           '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
           '--user', '65532:65532', '--memory', '128m', '--pids-limit', '128',
           '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777',
           '--mount', f'type=bind,src={config / "turnserver.conf"},dst=/etc/turnserver.conf,readonly',
           'osg-protected-turn:dev')
    time.sleep(1)
    turn = json.loads(docker('inspect', turn_name).stdout)[0]
    assert turn['State']['Running'], 'Generated TURN configuration failed to start'
    docker('run', '--rm', '--network', network,
           '--mount', f'type=bind,src={config},dst={config},readonly',
           '--mount', 'type=bind,src=/var/lib/osg-managed-config-test/relay_health.py,dst=/relay_health.py,readonly',
           '--entrypoint', 'python3', 'osg-protected-worker:dev', '/relay_health.py', str(config))
    docker('run', '-d', '--name', worker_name, '--network', 'none', '--read-only',
           '--cap-drop', 'ALL', '--cap-add', 'CHOWN', '--cap-add', 'FOWNER', '--cap-add', 'DAC_OVERRIDE',
           '--memory', '256m', '--pids-limit', '128', '--user', '0:0',
           '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777',
           '--env-file', str(config / 'worker.env'), '--mount', f'type=bind,src={root},dst={root}',
           '--mount', f'type=bind,src={root / "runtime"},dst=/run/osg-protected',
           '--mount', 'type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock',
           'osg-protected-worker:dev', 'uvicorn', 'worker.api:app', '--uds', '/run/osg-protected/control.sock',
           '--no-access-log', '--log-level', 'critical')
    socket_path = str(root / 'runtime/control.sock')
    check(socket_path, config / 'worker.env', attempts=15)
    connection = http.client.HTTPConnection('worker', timeout=3)
    connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.sock.connect(socket_path)
    connection.request('GET', '/cores')
    response = connection.getresponse()
    assert response.status == 403, 'Unauthenticated control request was accepted'
    connection.close()
    print('PASS generated private credentials, nonroot TURN startup, private worker socket and authenticated health', flush=True)
finally:
    for name in (worker_name, turn_name):
        subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(['docker', 'network', 'rm', network], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink(): shutil.rmtree(path)
        else: path.unlink()
