"""Run an actual approved core with generated content in the production sandbox.

No flags are inferred from a successful download or a generic dlopen probe.
Systems lacking an executable compatibility fixture stay unavailable.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time
import uuid
from fixtures import FIXTURES

SIZE = 64 + 1024 * 1024 * 4 + 262144 * 2


def qualify(system, library, bios, report_dir, runtime_root, native=False):
    if system not in FIXTURES:
        return {'passed': False, 'reason': 'Compatibility fixture not yet qualified for this system'}
    name, generate = FIXTURES[system]
    root = Path(runtime_root) / ('qualification-' + uuid.uuid4().hex)
    root.mkdir(parents=True, mode=0o755)
    content = root / 'content'; content.mkdir(mode=0o755)
    (content / name).write_bytes(generate())
    (root / 'frames').write_bytes(bytes(SIZE))
    os.chmod(root / 'frames', 0o666)
    os.mkfifo(root / 'input', 0o666); os.chmod(root / 'input', 0o666)
    (root / 'lease').write_text(str(time.monotonic() + 15))
    (root / 'options').write_text('')
    container = 'osg-qualification-' + uuid.uuid4().hex
    args = ['docker', 'run', '-d', '--name', container, '--network', 'none', '--read-only',
            '--user', '65532:65532', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
            '--memory', '1024m', '--memory-swap', '1024m', '--cpus', '2', '--pids-limit', '128',
            '--log-driver', 'none', '--ulimit', 'core=0', '--tmpfs', '/scratch:rw,noexec,nosuid,nodev,size=16m,uid=65532,gid=65532']
    for source, target, read_only in (
        (content, '/content', True), (library, '/core.so', True), (bios, '/bios', True),
        (root / 'frames', '/runtime/frames', False), (root / 'input', '/runtime/input', True),
        (root / 'lease', '/runtime/lease', True), (root / 'options', '/runtime/options', True)):
        args += ['--mount', f'type=bind,src={source},dst={target}' + (',readonly' if read_only else '')]
    args += ['osg-protected-runner:dev', '/core.so', '/content/' + name, '/runtime/frames', '/runtime/input']
    if native:
        from worker.native import command
        args = command('run', container.rsplit('-', 1)[-1], root,
                       ['/osg-runner', '/core.so', '/content/' + name, '/runtime/frames', '/runtime/input'],
                       content=content, core=library, bios=bios)
    result = {'passed': False, 'system': system, 'core_sha256': hashlib.sha256(Path(library).read_bytes()).hexdigest()}
    try:
        subprocess.run(args, check=True, stdout=subprocess.DEVNULL, timeout=20)
        deadline = time.monotonic() + 10
        frame_hashes = set()
        while time.monotonic() < deadline:
            with (root / 'frames').open('rb') as handle:
                header = struct.unpack('<16I', handle.read(64))
                if header[9] and not header[2] & 1 and header[3] and header[4]:
                    frame_hashes.add(hashlib.sha256(handle.read(header[3] * header[4] * 4)).hexdigest())
            if header[8] >= 90 and header[7] > 0:
                break
            time.sleep(.03)
        assert header[0] == 0x4f534731 and header[1] == 1
        assert header[8] >= 90 and header[7] > 0, 'No stable video/audio output'
        assert 45000 <= header[5] <= 65000
        if system in ('nes', 'cpc'):
            with (root / 'frames').open('rb') as handle:
                handle.seek(64)
                before = handle.read(header[3] * header[4] * 4)
            fd = os.open(root / 'input', os.O_WRONLY | os.O_NONBLOCK)
            os.write(fd, struct.pack('<IIII', 1, 0, 256, 0)); os.close(fd)
            time.sleep(.2)
            with (root / 'frames').open('rb') as handle:
                handle.seek(64)
                assert handle.read(len(before)) != before, 'Controller test failed'
        if native:
            unit = 'osg-run-' + container.rsplit('-', 1)[-1] + '.service'
            values = subprocess.check_output(['systemctl', 'show', unit, '-p', 'MainPID',
                       '-p', 'User', '-p', 'PrivateNetwork', '-p', 'RootDirectory', '-p', 'NoNewPrivileges'], text=True)
            settings = dict(line.split('=', 1) for line in values.splitlines() if '=' in line)
            assert settings['User'] == 'osg-emulator' and settings['PrivateNetwork'] == 'yes'
            assert settings['RootDirectory'] == '/opt/osg-protected/rootfs' and settings['NoNewPrivileges'] == 'yes'
            pid = int(settings['MainPID']); assert pid > 0
            assert os.readlink('/proc/' + str(pid) + '/ns/net') != os.readlink('/proc/self/ns/net')
            status = Path('/proc/' + str(pid) + '/status').read_text()
            assert '\nUid:\t0\t' not in status
            (root / 'lease').write_text(str(time.monotonic() - 1))
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if subprocess.run(['systemctl','is-active','--quiet',unit]).returncode: break
                time.sleep(.1)
            else: raise AssertionError('Native lease cleanup failed')
        else:
            inspection = json.loads(subprocess.check_output(['docker', 'inspect', container]))[0]
            assert inspection['HostConfig']['NetworkMode'] == 'none'
            assert inspection['HostConfig']['ReadonlyRootfs']
            assert inspection['Config']['User'] == '65532:65532'
            (root / 'lease').write_text(str(time.monotonic() - 1))
            subprocess.run(['docker', 'wait', container], check=True, stdout=subprocess.DEVNULL, timeout=3)
        result.update(passed=True, fps=header[5] / 1000, frames=header[8],
                      evidence='Generated original fixture: video, PCM, input/CPU execution, sandbox and lease cleanup')
    except Exception as error:
        result['reason'] = type(error).__name__ + ': qualification did not pass'
    finally:
        cleanup = ['systemctl','stop','osg-run-' + container.rsplit('-', 1)[-1]] if native else ['docker','rm','-f',container]
        subprocess.run(cleanup, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        shutil.rmtree(root)
    report = Path(report_dir) / (system + '.json')
    report.write_text(json.dumps(result, indent=2) + '\n')
    return result
