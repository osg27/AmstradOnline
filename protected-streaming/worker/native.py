"""Native systemd sandboxes. No container daemon or game-bearing media process."""
import json
import os
from pathlib import Path
import subprocess
from worker.supervisor import Supervisor


def properties(kind, runtime, content=None, core=None, bios=None):
    props = {
        'User': 'osg-emulator' if kind == 'run' else 'osg-media',
        'Group': 'osg-stream', 'RootDirectory': '/opt/osg-protected/rootfs',
        'MountAPIVFS': 'yes', 'PrivateDevices': 'yes', 'NoNewPrivileges': 'yes',
        'CapabilityBoundingSet': '', 'AmbientCapabilities': '',
        'ProtectSystem': 'strict', 'ProtectHome': 'yes',
        'ProtectKernelTunables': 'yes', 'ProtectKernelModules': 'yes',
        'ProtectControlGroups': 'yes', 'RestrictSUIDSGID': 'yes',
        'RestrictNamespaces': 'yes', 'LockPersonality': 'yes',
        'ProtectProc': 'invisible', 'ProcSubset': 'pid',
        'LimitCORE': '0', 'LimitNOFILE': '256', 'TasksMax': '128',
        'MemoryMax': '1G' if kind == 'run' else '384M', 'MemorySwapMax': '0',
        'CPUQuota': '200%' if kind == 'run' else '100%',
        'KillMode': 'control-group', 'TimeoutStopSec': '3', 'RuntimeMaxSec': '86500',
        'StandardError': 'null', 'UMask': '0077',
        'TemporaryFileSystem': '/tmp:rw,noexec,nosuid,nodev,size=16M,mode=1777 /scratch:rw,noexec,nosuid,nodev,size=64M,mode=1777',
        'WorkingDirectory': '/scratch',
    }
    readonly = ['/usr', f'{runtime}/lease:/runtime/lease']
    writable = []
    if kind == 'run':
        props['PrivateNetwork'] = 'yes'
        props['RestrictAddressFamilies'] = 'AF_UNIX'
        readonly += [f'{content}:/content', f'{core}:/core.so', f'{bios}:/bios',
                     f'{runtime}/options:/runtime/options', f'{runtime}/input:/runtime/input',
                     '/opt/osg-protected/bin/osg-runner:/osg-runner']
        writable += [f'{runtime}/frames:/runtime/frames']
    else:
        props['NetworkNamespacePath'] = '/run/netns/osg-protected'
        props['RestrictAddressFamilies'] = 'AF_UNIX AF_INET AF_NETLINK'
        readonly += [f'{runtime}/frames:/runtime/frames', '/opt/osg-protected/media:/app']
        writable += [f'{runtime}/input:/runtime/input']
    props['BindReadOnlyPaths'] = ' '.join(readonly)
    props['BindPaths'] = ' '.join(writable)
    return props


def command(kind, sid, runtime, executable, **mounts):
    args = ['systemd-run', '--quiet', '--collect', '--service-type=exec',
            '--description=OSG protected native process',
            '--unit=osg-' + kind + '-' + sid]
    if kind == 'media':
        args += ['--pipe', '--wait']
    else:
        args += ['--property=StandardOutput=null']
    for key, value in properties(kind, runtime, **mounts).items():
        args += ['--property=' + key + '=' + value]
    return args + executable


class NativeSupervisor(Supervisor):
    def qualification(self, system, admin_test=False):
        build = super().qualification(system, admin_test)
        if build.get('runtime') != 'native':
            raise ValueError('Native execution has not been qualified')
        return build

    def recover(self):
        result = subprocess.run(['systemctl', 'list-units', '--all', '--plain', '--no-legend',
                                 'osg-run-*.service', 'osg-media-*.service'],
                                check=True, capture_output=True, text=True, timeout=15)
        import re
        for line in result.stdout.splitlines():
            unit = line.split()[0] if line.split() else ''
            if re.fullmatch(r'osg-(run|media)-[a-f0-9]{32}\.service', unit):
                self.stop_unit(unit)
        # Base recovery without any container commands.
        self.db.execute("UPDATE sessions SET status='closed' WHERE status NOT IN ('closed','expired','failed')")
        self.db.commit()
        import shutil
        for path in self.root.glob('session-*'):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)

    @staticmethod
    def stop_unit(unit):
        subprocess.run(['systemctl', 'stop', unit], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=15)
        result = subprocess.run(['systemctl', 'show', unit, '-p', 'ActiveState', '--value'],
                                capture_output=True, text=True, timeout=10)
        if result.stdout.strip() not in ('', 'inactive', 'failed'):
            raise RuntimeError('Native process cleanup incomplete')

    def launch(self, sid, entry, content, build, manifest):
        runtime = entry['runtime']
        subprocess.run(command('run', sid, runtime,
                               ['/osg-runner', '/core.so', '/content/' + manifest['entrypoint'],
                                '/runtime/frames', '/runtime/input'],
                               content=content, core=build['path'], bios=build['bios']),
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        turn = os.environ.get('PROTECTED_TURN_URI', '')
        if not turn.startswith(('turn://', 'turns://')):
            raise ValueError('Private relay required')
        # Secrets travel over inherited stdin to the media bootstrap, never in
        # command lines, systemd descriptions, browser APIs or journald.
        media = command('media', sid, runtime, ['/usr/bin/python3', '-I', '/app/bootstrap.py'])
        process = subprocess.Popen(media, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, bufsize=0)
        entry['media'] = process
        config = {'TURN_URI': turn, 'VIDEO_KBPS': str(max(250, min(8000, int(os.environ.get('PROTECTED_VIDEO_KBPS', '2500'))))),
                  'MAX_HEIGHT': '0' if os.environ.get('PROTECTED_VIDEO_QUALITY') == 'native' else '480',
                  'VIDEO_CODEC': 'h264' if os.environ.get('PROTECTED_VIDEO_CODEC') == 'h264' else 'vp8'}
        process.stdin.write(json.dumps(config).encode() + b'\n'); process.stdin.flush()

    def runner_alive(self, sid):
        result = subprocess.run(['systemctl', 'show', 'osg-run-' + sid + '.service', '-p', 'ActiveState',
                                 '-p', 'Result', '-p', 'ExecMainStatus'],
                                capture_output=True, text=True, timeout=5)
        data = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
        alive = data.get('ActiveState') in ('active', 'activating')
        return alive, '' if alive else f"{data.get('ActiveState', '?')}/{data.get('Result', '')}/exit{data.get('ExecMainStatus', '')}"

    def cleanup(self, sid):
        for kind in ('media', 'run'):
            self.stop_unit('osg-' + kind + '-' + sid + '.service')

    def resources(self, sid):
        result = []
        for kind in ('run', 'media'):
            values = subprocess.check_output(['systemctl', 'show', 'osg-' + kind + '-' + sid,
                                              '-p', 'MemoryCurrent', '-p', 'TasksCurrent'], text=True, timeout=5)
            data = dict(line.split('=', 1) for line in values.splitlines() if '=' in line)
            result.append({'CPUPerc': '', 'MemUsage': data.get('MemoryCurrent', ''), 'PIDs': data.get('TasksCurrent', '')})
        return result
