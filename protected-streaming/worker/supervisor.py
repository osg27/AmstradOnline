"""Single-node admission and disposable containers. Private control plane only."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import sqlite3
import subprocess
import threading
import time
from app.protected.registry import approved_build, load_manifest
from app.protected.storage import asset_path, KEY

MAP_SIZE = 64 + 1024 * 1024 * 4 + 262144 * 2
LABEL = 'osg.protected=1'


class Supervisor:
    def __init__(self):
        self.root = Path(os.environ.get('PROTECTED_STATE_ROOT', '/var/lib/osg-protected/state')).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock_file = (self.root / 'supervisor.lock').open('w')
        fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.lock = threading.RLock()
        self.active = {}
        self.stopped = threading.Event()
        self.db = sqlite3.connect(self.root / 'sessions.sqlite', check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, status TEXT NOT NULL, expires REAL, started REAL NOT NULL)')
        # Recovery is fail closed: never resume a game after supervisor restart.
        self.recover()
        threading.Thread(target=self.monitor, daemon=True).start()

    @staticmethod
    def docker(*args, check=True):
        return subprocess.run(['docker', *args], check=check, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, text=True)

    def recover(self):
        result = self.docker('ps', '-aq', '--filter', 'label=' + LABEL)
        for container in result.stdout.split():
            self.docker('rm', '-f', container)
        self.db.execute("UPDATE sessions SET status='closed' WHERE status NOT IN ('closed','expired','failed')")
        self.db.commit()
        for path in self.root.glob('session-*'):
            if path.parent == self.root and path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)

    def qualification(self, system, admin_test=False):
        manifest = load_manifest(os.environ.get('PROTECTED_CORE_MANIFEST', '/etc/osg-protected/cores.json'))
        build = approved_build(system, manifest, os.environ.get('PROTECTED_CORE_ROOT', '/var/lib/osg-protected/cores'),
                               allow_admin_test=admin_test and os.environ.get('PROTECTED_ACCESS_SCOPE') == 'admin-only')
        bios_root = Path(os.environ.get('PROTECTED_BIOS_ROOT', '/var/lib/osg-protected/bios')).resolve()
        bios = (bios_root / system).resolve()
        if bios.parent != bios_root or not bios.is_dir():
            raise ValueError('Approved BIOS directory required (may be empty)')
        expected = build.get('bios_sha256', {})
        actual = {}
        for path in bios.rglob('*'):
            if path.is_symlink() or (not path.is_file() and not path.is_dir()):
                raise ValueError('Invalid BIOS storage')
            if path.is_file():
                actual[path.relative_to(bios).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError('BIOS fingerprint mismatch')
        build['bios'] = str(bios)
        return build

    @staticmethod
    def common(name, cpus, memory):
        return ['--name', name, '--label', LABEL, '--read-only', '--user', '65532:65532',
                '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--pids-limit', '128',
                '--cpus', str(cpus), '--memory', memory, '--memory-swap', memory,
                '--ulimit', 'core=0', '--ulimit', 'nofile=256:256', '--log-driver', 'none',
                '--stop-timeout', '2', '--restart', 'no', '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777']

    def start(self, request):
        with self.lock:
            if os.environ.get('PROTECTED_ISOLATION_ATTESTED') != '1':
                raise ValueError('Host isolation and egress policy must be verified')
            # Deliberately hard-capped to one until benchmarking. Configuration
            # can reduce admission to zero, never silently expand pilot capacity.
            limit = min(1, max(0, int(os.environ.get('PROTECTED_MAX_SESSIONS', '1'))))
            if len(self.active) >= limit:
                raise BlockingIOError('Protected capacity exhausted')
            sid = request['id']
            if not KEY.fullmatch(sid) or self.db.execute('SELECT 1 FROM sessions WHERE id=?', (sid,)).fetchone():
                raise ValueError('Invalid or reused session ID')
            build = self.qualification(request['system'], admin_test=request.get('admin_test', False))
            content = asset_path(os.environ['PROTECTED_ASSET_ROOT'], request['asset_key'])
            manifest = json.loads((content / '.osg-manifest.json').read_text())
            if manifest['sha256'] != request['asset_hash']:
                raise ValueError('Content revision mismatch')
            runtime = self.root / ('session-' + sid)
            runtime.mkdir(mode=0o750)
            os.chown(runtime, 0, int(os.environ.get('PROTECTED_IPC_GID', '65532')))
            frames = runtime / 'frames'
            with frames.open('wb') as handle:
                handle.truncate(MAP_SIZE)
            os.chown(frames, 0, int(os.environ.get('PROTECTED_IPC_GID', '65532')))
            os.chmod(frames, 0o660)
            os.mkfifo(runtime / 'input', 0o660)
            os.chown(runtime / 'input', 0, int(os.environ.get('PROTECTED_IPC_GID', '65532')))
            os.chmod(runtime / 'input', 0o660)
            (runtime / 'options').write_text(''.join(k + '=' + v + '\n' for k, v in build['options'].items()))
            os.chmod(runtime / 'options', 0o644)
            (runtime / 'lease').write_text(str(time.monotonic() + 15))
            os.chmod(runtime / 'lease', 0o444)
            duration = request['demo_seconds']
            if duration is not None and (type(duration) is not int or not 10 <= duration <= 86400):
                shutil.rmtree(runtime)
                raise ValueError('Invalid demo duration')
            started = time.time()
            # Startup has its own non-renewable deadline; demo starts on server
            # WebRTC connected state. Unlimited still has startup/idle cleanup.
            self.db.execute('INSERT INTO sessions VALUES (?,?,?,?)', (sid, 'starting', None, started))
            self.db.commit()
            entry = {'runtime': runtime, 'started': time.monotonic(), 'demo': duration,
                     'expiry': None, 'offered': False, 'media': None, 'connected': False,
                     'ipc_lock': threading.Lock()}
            self.active[sid] = entry
            try:
                self.launch(sid, entry, content, build, manifest)
                # Readiness is checked by monitor and bounded by startup timeout.
                return self.status(sid)
            except Exception:
                self.stop(sid, 'failed')
                raise

    def launch(self, sid, entry, content, build, manifest):
        runtime = entry['runtime']
        frames = runtime / 'frames'
        runner = ['run', '-d', *self.common('osg-run-' + sid, 2, '1024m'), '--network', 'none',
                  '--tmpfs', '/scratch:rw,noexec,nosuid,nodev,size=64m,uid=65532,gid=65532',
                  '--mount', f'type=bind,src={content},dst=/content,readonly',
                  '--mount', f'type=bind,src={build["path"]},dst=/core.so,readonly',
                  '--mount', f'type=bind,src={build["bios"]},dst=/bios,readonly',
                  '--mount', f'type=bind,src={frames},dst=/runtime/frames',
                  '--mount', f'type=bind,src={runtime / "input"},dst=/runtime/input,readonly',
                  '--mount', f'type=bind,src={runtime / "options"},dst=/runtime/options,readonly',
                  '--mount', f'type=bind,src={runtime / "lease"},dst=/runtime/lease,readonly',
                  os.environ.get('PROTECTED_RUNNER_IMAGE', 'osg-protected-runner:dev'),
                  '/core.so', '/content/' + manifest['entrypoint'],
                  '/runtime/frames', '/runtime/input']
        self.docker(*runner)
        turn = os.environ.get('PROTECTED_TURN_URI', '')
        if not turn.startswith(('turn://', 'turns://')):
            raise ValueError('Private relay configuration required')
        media = ['docker', 'run', '--rm', '-i', *self.common('osg-media-' + sid, 1, '384m'),
                 '--network', os.environ.get('PROTECTED_MEDIA_NETWORK', 'osg-protected-media'),
                 '--mount', f'type=bind,src={frames},dst=/runtime/frames,readonly',
                 '--mount', f'type=bind,src={runtime / "input"},dst=/runtime/input',
                 '--mount', f'type=bind,src={runtime / "lease"},dst=/runtime/lease,readonly',
                 '-e', 'TURN_URI', '-e', 'VIDEO_KBPS', '-e', 'MAX_HEIGHT', '-e', 'VIDEO_CODEC',
                 os.environ.get('PROTECTED_MEDIA_IMAGE', 'osg-protected-media:dev')]
        env = {**os.environ, 'TURN_URI': turn,
               'VIDEO_KBPS': str(max(250, min(8000, int(os.environ.get('PROTECTED_VIDEO_KBPS', '2500'))))),
               'MAX_HEIGHT': '0' if os.environ.get('PROTECTED_VIDEO_QUALITY') == 'native' else '480',
               'VIDEO_CODEC': 'vp8' if os.environ.get('PROTECTED_VIDEO_CODEC') == 'vp8' else 'h264'}
        entry['media'] = subprocess.Popen(media, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL, env=env, bufsize=0)

    def exchange(self, entry, message, timeout=20):
        process = entry['media']
        if not process or process.poll() is not None:
            raise RuntimeError('Media exited')
        process.stdin.write(json.dumps(message).encode() + b'\n')
        process.stdin.flush()
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        end = time.monotonic() + timeout
        data = b''
        try:
            while time.monotonic() < end:
                if not selector.select(max(0, end - time.monotonic())):
                    break
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    break
                data += chunk
                if len(data) > 70000:
                    break
                if b'\n' in data:
                    result = json.loads(data.split(b'\n')[0])
                    if result.get('failed'):
                        raise RuntimeError('Media failed')
                    return result
            raise RuntimeError('Media timeout')
        finally:
            selector.close()

    def offer(self, sid, payload):
        with self.lock:
            if sid not in self.active:
                raise KeyError(sid)
            entry = self.active[sid]
            if entry['offered']:
                raise ValueError('Only one peer per session')
            entry['offered'] = True
        # Negotiation can take seconds; do not hold admission/lease renewal lock.
        try:
            with entry['ipc_lock']:
                result = self.exchange(entry, payload)
                if result.get('type') != 'answer' or len(result.get('sdp', '')) > 65536:
                    raise ValueError('Invalid answer')
            return result
        except Exception:
            self.stop(sid, 'failed')
            raise

    def status(self, sid):
        with self.lock:
            row = self.db.execute('SELECT status,expires,started FROM sessions WHERE id=?', (sid,)).fetchone()
            if not row:
                raise KeyError(sid)
            status, expiry, _ = row
            entry = self.active.get(sid)
            remaining = max(0, int(entry['expiry'] - time.monotonic())) if entry and entry['expiry'] else None
            return {'id': sid, 'status': status, 'expires_at': expiry, 'remaining_seconds': remaining}

    def cleanup(self, sid):
        # Never release admission until both containers are removed.
        for prefix in ('osg-media-', 'osg-run-'):
            result = self.docker('rm', '-f', prefix + sid, check=False)
            if result.returncode and self.docker('ps', '-aq', '--filter', 'name=^/' + prefix + sid + '$').stdout.strip():
                raise RuntimeError('Container cleanup incomplete')

    def stop(self, sid, status='closed'):
        with self.lock:
            entry = self.active.get(sid)
            if entry:
                self.cleanup(sid)
                process = entry['media']
                if process:
                    try:
                        process.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)
                shutil.rmtree(entry['runtime'])
                del self.active[sid]
                self.db.execute('UPDATE sessions SET status=? WHERE id=?', (status, sid))
                self.db.commit()
            return self.status(sid)

    def monitor(self):
        while not self.stopped.wait(1):
            with self.lock:
                for sid, entry in list(self.active.items()):
                    try:
                        now = time.monotonic()
                        if entry['expiry'] is not None and now >= entry['expiry']:
                            self.stop(sid, 'expired')
                            continue
                        # A read-only bind in each container observes this same
                        # inode. Neither sandbox can extend its own lease.
                        lease = min(now + 10, entry['expiry']) if entry['expiry'] else now + 10
                        with (entry['runtime'] / 'lease').open('r+') as handle:
                            handle.write(f'{lease:.6f}'.ljust(40))
                            handle.truncate()
                        if not entry['connected'] and now - entry['started'] > 60:
                            self.stop(sid, 'closed')
                            continue
                        if not entry['ipc_lock'].acquire(blocking=False):
                            continue
                        try:
                            state = self.exchange(entry, {'type': 'status'}, timeout=3)
                        finally:
                            entry['ipc_lock'].release()
                        if state.get('connected'):
                            if not entry['connected']:
                                entry['connected'] = True
                                entry['expiry'] = now + entry['demo'] if entry['demo'] is not None else None
                                expiry = time.time() + entry['demo'] if entry['demo'] is not None else None
                                self.db.execute("UPDATE sessions SET status='running',expires=? WHERE id=?", (expiry, sid))
                                self.db.commit()
                            entry['last_connected'] = now
                        elif entry['connected'] and now - entry.get('last_connected', now) > 10:
                            self.stop(sid)
                            continue
                        if state.get('idle_seconds', 0) > 90:
                            self.stop(sid)
                    except Exception:
                        try:
                            self.stop(sid, 'failed')
                        except Exception:
                            # Retain reservation and retry; never admit another
                            # player when cleanup cannot be confirmed.
                            pass

    def shutdown(self):
        self.stopped.set()
        with self.lock:
            for sid in list(self.active):
                self.stop(sid)
