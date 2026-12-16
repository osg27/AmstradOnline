"""Generate dedicated systemd units; existing application units are untouched."""
import argparse
import ipaddress
import json
from pathlib import Path
import re
from configure import atomic_write


def generate(app_dir, unit_dir='/etc/systemd/system', config_root='/etc/osg-protected'):
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', app_dir):
        raise ValueError('Deployment path must not contain shell/systemd metacharacters')
    state = json.loads((Path(config_root) / 'managed.json').read_text())
    relay = str(ipaddress.ip_network(state.get('network_cidr', '172.31.240.0/28')).network_address + 2)
    group = state['api_gid']
    relay_dependency = ' osg-protected-turn.service' if state.get('managed_turn', True) else ''
    common = '--read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 128 --log-driver none --ulimit core=0 --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777'
    units = {
        'osg-protected-network.service': f'''[Unit]
Description=OSG protected media isolation
Requires=docker.service
After=docker.service network-online.target
PartOf=docker.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/python3 {app_dir}/protected-streaming/deploy/network.py {config_root}
[Install]
WantedBy=multi-user.target
''',
        'osg-protected-turn.service': f'''[Unit]
Description=OSG private gameplay TURN relay
Requires=osg-protected-network.service
After=osg-protected-network.service
PartOf=docker.service
[Service]
Restart=always
RestartSec=3
ExecStartPre=-/usr/bin/docker rm -f osg-protected-turn
ExecStart=/usr/bin/docker run --rm --name osg-protected-turn {common} --user 65532:65532 --cpus 0.5 --memory 128m --memory-swap 128m --network osg-protected-media --ip {relay} --publish 0.0.0.0:49160-49179:49160-49179/udp --mount type=bind,src={config_root}/turnserver.conf,dst=/etc/turnserver.conf,readonly osg-protected-turn:dev
ExecStop=/usr/bin/docker stop -t 3 osg-protected-turn
TimeoutStopSec=10
[Install]
WantedBy=multi-user.target
''',
        'osg-protected-worker.service': f'''[Unit]
Description=OSG protected native streaming worker
Requires=docker.service osg-protected-network.service{relay_dependency}
After=docker.service osg-protected-network.service{relay_dependency}
PartOf=docker.service
[Service]
Restart=always
RestartSec=3
Group={group}
RuntimeDirectory=osg-protected
RuntimeDirectoryMode=0750
UMask=0007
ExecStartPre=-/usr/bin/docker rm -f osg-protected-controller
ExecStart=/usr/bin/docker run --rm --name osg-protected-controller {common} --network none --user 0:{group} --cap-add CHOWN --cap-add FOWNER --cap-add DAC_OVERRIDE --cpus 0.5 --memory 256m --memory-swap 256m --env-file {config_root}/worker.env --mount type=bind,src=/var/lib/osg-protected,dst=/var/lib/osg-protected --mount type=bind,src={config_root},dst={config_root},readonly --mount type=bind,src=/run/osg-protected,dst=/run/osg-protected --mount type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock osg-protected-worker:dev uvicorn worker.api:app --uds /run/osg-protected/control.sock --workers 1 --no-access-log --log-level critical
ExecStop=/usr/bin/docker stop -t 5 osg-protected-controller
TimeoutStopSec=15
[Install]
WantedBy=multi-user.target
''',
        'osg-protected-core-install.service': f'''[Unit]
Description=Install remaining OSG native emulator cores
Requires=docker.service
After=docker.service osg-protected-worker.service
[Service]
Type=oneshot
Nice=19
IOSchedulingClass=idle
ExecStart=/usr/bin/python3 {app_dir}/protected-streaming/deploy/install_cores.py --app-dir {app_dir} --phase remaining
ExecStopPost=/usr/bin/python3 {app_dir}/protected-streaming/deploy/stop_builds.py
TimeoutStartSec=infinity
TimeoutStopSec=15
''',
        'osg-protected-health.service': f'''[Unit]
Description=Check OSG protected worker health
After=osg-protected-worker.service
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {app_dir}/protected-streaming/deploy/health_service.py
''',
        'osg-protected-health.timer': '''[Unit]
Description=Monitor OSG protected gameplay infrastructure
[Timer]
OnBootSec=90
OnUnitActiveSec=60
Unit=osg-protected-health.service
[Install]
WantedBy=timers.target
''',
    }
    for name, text in units.items():
        atomic_write(Path(unit_dir) / name, text, 0o644)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--app-dir', required=True)
    args = parser.parse_args()
    generate(args.app_dir)
