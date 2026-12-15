import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from worker.supervisor import Supervisor


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        for name in ('state', 'cores', 'assets', 'bios/nes'):
            (root / name).mkdir(parents=True)
        (root / 'cores/test_libretro.so').write_bytes(b'fake-build')
        self.key = 'a' * 32
        self.sid = 'b' * 32
        content = root / 'assets' / self.key
        content.mkdir()
        (content / 'game.nes').write_bytes(b'game')
        (content / '.osg-manifest.json').write_text(json.dumps({'entrypoint': 'game.nes', 'sha256': 'c'*64}))
        approval = {'nes': dict(library='test_libretro.so', sha256=hashlib.sha256(b'fake-build').hexdigest(),
                               compatibility_tested=True, security_tested=True, commercial_use_approved=True,
                               bios_use_approved=True, reviewer='synthetic tests', evidence='unit-test only', bios_sha256={})}
        (root / 'cores.json').write_text(json.dumps(approval))
        self.env = patch.dict(os.environ, {'PROTECTED_ASSET_ROOT': str(root / 'assets'),
            'PROTECTED_CORE_ROOT': str(root / 'cores'), 'PROTECTED_BIOS_ROOT': str(root / 'bios'),
            'PROTECTED_CORE_MANIFEST': str(root / 'cores.json'), 'PROTECTED_ISOLATION_ATTESTED': '1',
            'PROTECTED_TURN_URI': 'turn://test:test@turn.example.test:3478', 'PROTECTED_MAX_SESSIONS': '1'})
        self.env.start()
        self.supervisor = Supervisor.__new__(Supervisor)
        self.supervisor.root = root / 'state'
        self.supervisor.lock = threading.RLock()
        self.supervisor.active = {}
        self.supervisor.db = sqlite3.connect(':memory:')
        self.supervisor.db.execute('CREATE TABLE sessions (id TEXT PRIMARY KEY,status TEXT,expires REAL,started REAL)')
        self.docker = patch.object(self.supervisor, 'docker', return_value=Mock(stdout='', returncode=0)).start()
        self.process = patch('worker.supervisor.subprocess.Popen', return_value=Mock()).start()
        self.body = dict(id=self.sid, system='nes', asset_key=self.key, asset_hash='c'*64, demo_seconds=10)

    def tearDown(self):
        patch.stopall()
        self.env.stop()
        self.supervisor.db.close()
        self.temp.cleanup()

    def test_single_admission_cannot_be_raised_before_benchmark_and_cleanup_releases_slot(self):
        self.assertEqual(self.supervisor.start(self.body)['status'], 'starting')
        with patch.dict(os.environ, {'PROTECTED_MAX_SESSIONS': '99'}), self.assertRaises(BlockingIOError):
            self.supervisor.start({**self.body, 'id': 'd'*32})
        self.supervisor.stop(self.sid)
        self.assertFalse(self.supervisor.active)
        self.assertFalse((self.supervisor.root / ('session-' + self.sid)).exists())
        self.assertEqual(self.supervisor.status(self.sid)['status'], 'closed')

    def test_runner_and_media_have_separate_read_only_content_boundaries(self):
        self.supervisor.start(self.body)
        runner = self.docker.call_args.args
        media = self.process.call_args.args[0]
        self.assertIn('none', runner)
        self.assertIn('--read-only', runner)
        self.assertIn('--cap-drop', runner)
        self.assertTrue(any('dst=/content,readonly' in arg for arg in runner))
        self.assertFalse(any('/content' in arg or '/cores' in arg or '/bios' in arg or 'docker.sock' in arg for arg in media))
        self.assertTrue(any('dst=/runtime/lease,readonly' in arg for arg in runner))
        self.assertTrue(any('dst=/runtime/lease,readonly' in arg for arg in media))

    def test_one_offer_only_and_timeout_stops_both_containers(self):
        self.supervisor.start(self.body)
        with patch.object(self.supervisor, 'exchange', return_value={'type': 'answer', 'sdp': 'test'}):
            self.supervisor.offer(self.sid, {'type': 'offer', 'sdp': 'test'})
            with self.assertRaises(ValueError):
                self.supervisor.offer(self.sid, {'type': 'offer', 'sdp': 'test'})
        self.supervisor.stop(self.sid)
        with self.assertRaises(ValueError):
            self.supervisor.start(self.body)  # IDs cannot be replayed after cleanup.

    def test_expiry_is_server_owned_and_stops_without_browser_poll(self):
        self.supervisor.start(self.body)
        self.supervisor.active[self.sid]['expiry'] = time.monotonic() - 1
        self.supervisor.stopped = Mock()
        self.supervisor.stopped.wait.side_effect = [False, True]
        self.supervisor.monitor()
        self.assertEqual(self.supervisor.status(self.sid)['status'], 'expired')
        self.assertFalse(self.supervisor.active)

    def test_unlimited_still_has_abandoned_startup_cleanup(self):
        self.supervisor.start({**self.body, 'demo_seconds': None})
        self.supervisor.active[self.sid]['started'] = time.monotonic() - 61
        self.supervisor.stopped = Mock()
        self.supervisor.stopped.wait.side_effect = [False, True]
        self.supervisor.monitor()
        self.assertEqual(self.supervisor.status(self.sid)['status'], 'closed')

    def test_isolation_attestation_and_bios_hash_must_match(self):
        with patch.dict(os.environ, {'PROTECTED_ISOLATION_ATTESTED': '0'}), self.assertRaises(ValueError):
            self.supervisor.start(self.body)
        bios_root = Path(os.environ['PROTECTED_BIOS_ROOT'])
        (bios_root / 'nes/unapproved.rom').write_bytes(b'firmware')
        with self.assertRaises(ValueError):
            self.supervisor.start(self.body)
        self.assertFalse(self.supervisor.active)


if __name__ == '__main__':
    unittest.main()
