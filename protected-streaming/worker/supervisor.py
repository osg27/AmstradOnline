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
# Session states reported to the player:
#   starting     emulator process launching / loading the game
#   connecting   emulator is producing frames, waiting for the browser's offer
#   waiting      browser connected, waiting for proven video packets
#   playing      gameplay confirmed server-side; the demo timer runs from here
#   reconnecting browser link dropped after play began (timer keeps running)
#   expired / failed / closed   terminal
STARTUP_TIMEOUT = 75      # seconds from launch to confirmed gameplay
RECONNECT_GRACE = 12      # seconds a dropped browser link may recover
STALL_LIMIT = 12          # seconds without new emulator frames while playing
IDLE_LIMIT = 180          # seconds without any player input
GATE_FRAMES = 30          # emulator frames and encoded video packets required
GATE_PACKETS = 10
FAIL_REASON = {'starting': 'emulator_no_video', 'connecting': 'browser_did_not_connect',
               'waiting': 'no_gameplay_frames'}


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
        for column in ('reason TEXT', 'detail TEXT', 'preview INTEGER'):
            try:
                self.db.execute('ALTER TABLE sessions ADD COLUMN ' + column)
            except sqlite3.OperationalError:
                pass  # already migrated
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
            self.db.execute('INSERT INTO sessions (id,status,expires,started) VALUES (?,?,?,?)', (sid, 'starting', None, started))
            self.db.commit()
            entry = {'runtime': runtime, 'started': time.monotonic(), 'demo': duration,
                     'expiry': None, 'offered': False, 'media': None, 'connected': False,
                     'phase': 'starting', 'diag': {}, 'playing': False, 'preview': bool(request.get('preview')),
                     'last_frames': 0, 'frames_at': time.monotonic(), 'lost_at': None,
                     'ipc_lock': threading.Lock()}
            self.db.execute('UPDATE sessions SET preview=? WHERE id=?', (int(entry['preview']), sid))
            self.db.commit()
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
               'VIDEO_CODEC': 'h264' if os.environ.get('PROTECTED_VIDEO_CODEC') == 'h264' else 'vp8'}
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
            row = self.db.execute('SELECT status,expires,started,reason,detail,preview FROM sessions WHERE id=?', (sid,)).fetchone()
            if not row:
                raise KeyError(sid)
            status, expiry, _, reason, detail, preview = row
            entry = self.active.get(sid)
            remaining = max(0, int(entry['expiry'] - time.monotonic())) if entry and entry['expiry'] else None
            if entry:
                status, diagnostics, preview = entry['phase'], entry['diag'], entry['preview']
            else:
                try:
                    diagnostics = json.loads(detail) if detail else {}
                except ValueError:
                    diagnostics = {}
            return {'id': sid, 'status': status, 'expires_at': expiry, 'remaining_seconds': remaining,
                    'reason': reason, 'preview': bool(preview), 'disks': diagnostics.get('disks', 0),
                    'diagnostics': diagnostics}

    def runner_alive(self, sid):
        """Overridden by the native supervisor. Returns (alive, detail)."""
        return True, ''

    def set_phase(self, sid, entry, phase):
        if entry['phase'] != phase:
            entry['phase'] = phase
            self.db.execute('UPDATE sessions SET status=? WHERE id=?', (phase, sid))
            self.db.commit()

    def cleanup(self, sid):
        # Never release admission until both containers are removed.
        for prefix in ('osg-media-', 'osg-run-'):
            result = self.docker('rm', '-f', prefix + sid, check=False)
            if result.returncode and self.docker('ps', '-aq', '--filter', 'name=^/' + prefix + sid + '$').stdout.strip():
                raise RuntimeError('Container cleanup incomplete')

    def stop(self, sid, status='closed', reason=None):
        with self.lock:
            entry = self.active.get(sid)
            if entry:
                entry['phase'] = status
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
                self.db.execute('UPDATE sessions SET status=?,reason=?,detail=? WHERE id=?',
                                (status, reason, json.dumps(entry['diag']), sid))
                self.db.commit()
            return self.status(sid)

    def monitor(self):
        while not self.stopped.wait(1):
            with self.lock:
                for sid, entry in list(self.active.items()):
                    try:
                        self.tick(sid, entry)
                    except Exception:
                        try:
                            self.stop(sid, 'failed', 'monitor_error')
                        except Exception:
                            # Retain reservation and retry; never admit another
                            # player when cleanup cannot be confirmed.
                            pass

    def tick(self, sid, entry):
        now = time.monotonic()
        if entry['expiry'] is not None and now >= entry['expiry']:
            self.stop(sid, 'expired', 'demo_expired')
            return
        # A read-only bind in each container observes this same inode. Neither
        # sandbox can extend its own lease.
        lease = min(now + 10, entry['expiry']) if entry['expiry'] else now + 10
        with (entry['runtime'] / 'lease').open('r+') as handle:
            handle.write(f'{lease:.6f}'.ljust(40))
            handle.truncate()
        if not entry['ipc_lock'].acquire(blocking=False):
            return  # offer negotiation in progress
        try:
            state = self.exchange(entry, {'type': 'status'}, timeout=3)
        except Exception:
            entry['diag'] = {**entry['diag'], 'media_unreachable': True}
            self.stop(sid, 'failed', 'media_failed')
            return
        finally:
            entry['ipc_lock'].release()
        alive, exit_detail = self.runner_alive(sid)
        state['runner_alive'] = alive
        if exit_detail:
            state['runner_exit'] = exit_detail
        entry['diag'] = state
        if state.get('runner_error') or not alive:
            self.stop(sid, 'failed', 'emulator_failed' if state.get('runner_error') or state.get('runner_stage', 0) < 6 else 'emulator_exited')
            return
        if state.get('failed'):
            self.stop(sid, 'failed', 'stream_failed')
            return
        frames = state.get('frames_generated', 0)
        if frames != entry['last_frames']:
            entry['last_frames'], entry['frames_at'] = frames, now
        connected = bool(state.get('connected'))
        ready = state.get('runner_stage', 0) >= 6 and frames >= 2
        if entry['playing']:
            if connected:
                entry['lost_at'] = None
                self.set_phase(sid, entry, 'playing')
            else:
                entry['lost_at'] = entry['lost_at'] or now
                self.set_phase(sid, entry, 'reconnecting')
                if now - entry['lost_at'] > RECONNECT_GRACE:
                    self.stop(sid, 'closed', 'connection_lost')
                    return
            if now - entry['frames_at'] > STALL_LIMIT:
                self.stop(sid, 'failed', 'emulator_stalled')
                return
            if state.get('idle_seconds', 0) > IDLE_LIMIT:
                self.stop(sid, 'closed', 'idle')
            return
        # Not yet playing: the demo allowance is untouched until the server has
        # seen the emulator producing frames AND encoded video leaving for a
        # connected peer.
        proven = (connected and frames >= GATE_FRAMES and state.get('frames_pushed', 0) >= GATE_FRAMES
                  and state.get('video_packets', 0) >= GATE_PACKETS and now - entry['frames_at'] < 3)
        if proven:
            entry['playing'] = True
            entry['expiry'] = now + entry['demo'] if entry['demo'] is not None else None
            expiry = time.time() + entry['demo'] if entry['demo'] is not None else None
            self.db.execute('UPDATE sessions SET expires=? WHERE id=?', (expiry, sid))
            self.set_phase(sid, entry, 'playing')
            return
        phase = 'starting' if not ready else 'connecting' if not connected else 'waiting'
        self.set_phase(sid, entry, phase)
        if now - entry['started'] > STARTUP_TIMEOUT:
            self.stop(sid, 'failed', FAIL_REASON[phase])

    def shutdown(self):
        self.stopped.set()
        with self.lock:
            for sid in list(self.active):
                self.stop(sid)
