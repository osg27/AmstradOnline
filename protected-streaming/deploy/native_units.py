"""Install native managed services; normal website services remain independent."""
import argparse
import json
from pathlib import Path
from configure import atomic_write


def generate(config='/etc/osg-protected', units='/etc/systemd/system'):
    state = json.loads((Path(config) / 'managed.json').read_text())
    gid = state['api_gid']
    base = '/opt/osg-protected'
    entries = {
      'osg-protected-network.service': f'''[Unit]
Description=OSG native media isolation
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/python3 {base}/deploy/native_network.py
[Install]
WantedBy=multi-user.target
''',
      'osg-protected-turn.service': f'''[Unit]
Description=OSG native private gameplay relay
Requires=osg-protected-network.service
After=osg-protected-network.service
[Service]
User=osg-relay
Group=osg-relay
RootDirectory={base}/rootfs
MountAPIVFS=yes
BindReadOnlyPaths=/usr {config}/turnserver.conf:/etc/turnserver.conf
TemporaryFileSystem=/tmp:rw,noexec,nosuid,nodev,size=16M
NetworkNamespacePath=/run/netns/osg-protected
ExecStart=/usr/bin/turnserver -c /etc/turnserver.conf
Restart=always
RestartSec=3
NoNewPrivileges=yes
CapabilityBoundingSet=
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
RestrictAddressFamilies=AF_UNIX AF_INET
LimitCORE=0
TasksMax=128
MemoryMax=128M
MemorySwapMax=0
CPUQuota=50%
StandardOutput=null
StandardError=null
[Install]
WantedBy=multi-user.target
''',
      'osg-protected-worker.service': f'''[Unit]
Description=OSG native protected streaming controller
Requires=osg-protected-turn.service
After=osg-protected-turn.service
[Service]
Type=simple
User=root
Group={gid}
RuntimeDirectory=osg-protected
RuntimeDirectoryMode=0750
UMask=0007
WorkingDirectory={base}/controller
Environment=PYTHONDONTWRITEBYTECODE=1
EnvironmentFile={config}/worker.env
ExecStart={base}/venv/bin/uvicorn worker.api:app --uds /run/osg-protected/control.sock --workers 1 --no-access-log --log-level critical
ExecStopPost=/usr/bin/python3 {base}/deploy/native_cleanup.py
Restart=always
RestartSec=3
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/osg-protected /run/osg-protected
PrivateTmp=yes
NoNewPrivileges=yes
LimitCORE=0
TasksMax=128
MemoryMax=256M
MemorySwapMax=0
CPUQuota=50%
StandardOutput=null
StandardError=null
[Install]
WantedBy=multi-user.target
''',
      'osg-protected-health.service': f'''[Unit]
Description=Check native protected streaming
After=osg-protected-worker.service
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {base}/deploy/native_health.py
''',
      'osg-protected-health.timer': '''[Unit]
Description=Check native streaming every minute
[Timer]
OnBootSec=90
OnUnitActiveSec=60
Unit=osg-protected-health.service
[Install]
WantedBy=timers.target
''',
      'osg-protected-core-install.service': f'''[Unit]
Description=Install additional native protected cores
After=osg-protected-worker.service
[Service]
Type=oneshot
Nice=19
IOSchedulingClass=idle
ExecStart=/usr/bin/python3 {base}/deploy/native_install.py --phase remaining
ExecStopPost=/usr/bin/python3 {base}/deploy/native_stop_builds.py
TimeoutStartSec=infinity
TimeoutStopSec=15
'''
    }
    for name, value in entries.items(): atomic_write(Path(units) / name, value, 0o644)


if __name__ == '__main__': generate()
