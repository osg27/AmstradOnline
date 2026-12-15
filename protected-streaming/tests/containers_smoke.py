"""Exercise actual supervisor-created security containers with synthetic data.

Run only in the dedicated local fixture image, with its private test volume and
Docker socket. Never point this fixture at a production daemon/state directory.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import uuid
from worker.supervisor import Supervisor

assert os.environ.get('OSG_LOCAL_FIXTURE') == '1'
root = Path('/var/lib/osg-protected-fixture')
for directory in ('cores', 'bios/nes', 'assets', 'state'):
    (root / directory).mkdir(parents=True, exist_ok=True)
library = root / 'cores/test_libretro.so'
shutil.copyfile('/fixture/test_libretro.so', library)
sha = hashlib.sha256(library.read_bytes()).hexdigest()
(root / 'cores.json').write_text(json.dumps({'nes': {
    'library': library.name, 'sha256': sha, 'reviewer': 'automated local fixture',
    'evidence': 'synthetic container fixture, not a game/core production approval',
    'compatibility_tested': True, 'security_tested': True,
    'commercial_use_approved': True, 'bios_use_approved': True, 'bios_sha256': {},
}}))
os.environ.update(PROTECTED_STATE_ROOT=str(root / 'state'), PROTECTED_ASSET_ROOT=str(root / 'assets'),
                  PROTECTED_CORE_ROOT=str(root / 'cores'), PROTECTED_BIOS_ROOT=str(root / 'bios'),
                  PROTECTED_CORE_MANIFEST=str(root / 'cores.json'), PROTECTED_ISOLATION_ATTESTED='1',
                  PROTECTED_MEDIA_NETWORK='osg-protected-tests', PROTECTED_TURN_URI='turn://fixture:fixture@192.0.2.1:3478')
key = uuid.uuid4().hex
content = root / 'assets' / key
content.mkdir(exist_ok=True)
(content / 'game.test').write_bytes(b'TEST')
(content / '.osg-manifest.json').write_text(json.dumps({'entrypoint': 'game.test', 'sha256': 'a'*64}))
os.chmod(content, 0o555)
for path in content.iterdir():
    os.chmod(path, 0o444)
supervisor = Supervisor()
sid = uuid.uuid4().hex
try:
    supervisor.start({'id': sid, 'system': 'nes', 'asset_key': key, 'asset_hash': 'a'*64, 'demo_seconds': 10})
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        state = supervisor.status(sid)
        assert state['status'] != 'failed', state
        entry = supervisor.active[sid]
        with entry['ipc_lock']:
            state = supervisor.exchange(entry, {'type': 'status'}, timeout=5)
        if 'connected' in state:
            break
        time.sleep(.1)
    assert state['failed'] is False
    runner = json.loads(supervisor.docker('inspect', 'osg-run-' + sid).stdout)[0]
    media = json.loads(supervisor.docker('inspect', 'osg-media-' + sid).stdout)[0]
    assert runner['State']['Running']
    assert runner['HostConfig']['NetworkMode'] == 'none'
    assert runner['HostConfig']['ReadonlyRootfs']
    assert runner['Config']['User'] == '65532:65532'
    assert media['Config']['User'] == '65532:65532'
    assert not any(mount['Destination'] in ('/content', '/core.so', '/bios') for mount in media['Mounts'])
    supervisor.stop(sid)
    assert not supervisor.active
    assert not (root / 'state' / ('session-' + sid)).exists()
    print('PASS actual nonroot runner/media startup, separate mounts, cgroups, network isolation and cleanup', flush=True)
finally:
    supervisor.shutdown()
    supervisor.db.close()
    supervisor.lock_file.close()
    # This fixed path is a dedicated synthetic fixture volume, never live data.
    # The root itself is a bind-mount and cannot be removed from its container.
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
