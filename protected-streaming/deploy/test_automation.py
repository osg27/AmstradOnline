"""No production paths or Docker daemon used by these setup regression tests."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from configure import configure, update_env
from units import generate
from fixtures import FIXTURES


class DeploymentTests(unittest.TestCase):
    def test_repeat_configuration_preserves_credentials_uploads_and_unrelated_env(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            app = root / 'app'; app.mkdir()
            (app / 'backend').mkdir()
            (app / '.env').write_text('DATABASE_URL=unchanged\nJWT_SECRET=do-not-touch\n')
            config, data = root / 'config', root / 'data'
            with patch('configure.os.chown', create=True), patch('configure.subprocess.check_output', return_value='[]'):
                first = configure(config, data, app, '8.8.8.8', 123)
                (data / 'assets/user-game').write_bytes(b'private test content')
                (config / 'overrides.json').write_text(json.dumps({'PROTECTED_VIDEO_KBPS': '1500'}))
                second = configure(config, data, app, '8.8.8.8', 123)
            self.assertEqual(first['token'], second['token'])
            self.assertEqual(first['turn_password'], second['turn_password'])
            self.assertEqual((data / 'assets/user-game').read_bytes(), b'private test content')
            self.assertIn('JWT_SECRET=do-not-touch', (app / '.env').read_text())
            self.assertIn('PROTECTED_ADMIN_ONLY=1', (app / '.env').read_text())
            self.assertIn('PROTECTED_VIDEO_KBPS=1500', (config / 'worker.env').read_text())
            self.assertNotIn(first['token'], (config / 'turnserver.conf').read_text())
            if os.name != 'nt':
                self.assertEqual((config / 'worker.env').stat().st_mode & 0o777, 0o600)
                self.assertEqual((app / '.env').stat().st_mode & 0o777, 0o640)

    def test_network_does_not_overlap_existing_vps_routes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); app = root / 'app'; app.mkdir()
            routes = json.dumps([{'dst': '172.31.0.0/16', 'dev': 'eth0'}])
            with patch('configure.os.chown', create=True), patch('configure.subprocess.check_output', return_value=routes):
                state = configure(root / 'config', root / 'data', app, '8.8.8.8', 123)
            self.assertEqual(state['network_cidr'], '10.254.240.0/28')

    def test_env_updates_are_idempotent_not_appended_repeatedly(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / '.env'
            path.write_text('A=old\nA=duplicate\nB=keep\n')
            update_env(path, {'A': 'new'})
            before = path.read_bytes(); update_env(path, {'A': 'new'})
            self.assertEqual(before, path.read_bytes())
            self.assertEqual(path.read_text().count('A='), 1)
            self.assertIn('B=keep', path.read_text())

    def test_units_have_no_public_control_port_and_have_persistent_storage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); config = root / 'config'; config.mkdir()
            (config / 'managed.json').write_text(json.dumps({'api_gid': 123}))
            generate('/opt/amstrad-multiplayer', root / 'units', config)
            worker = (root / 'units/osg-protected-worker.service').read_text()
            self.assertIn('--network none', worker)
            self.assertIn('--uds /run/osg-protected/control.sock', worker)
            self.assertNotIn('--publish', worker)
            self.assertIn('/var/lib/osg-protected', worker)
            self.assertIn('--memory 256m', worker)
            self.assertIn('--cap-drop ALL', worker)
            self.assertNotIn('DEVELOPER_SHOWCASE_ENABLED=1', worker)
            turn = (root / 'units/osg-protected-turn.service').read_text()
            self.assertIn('49160-49179', turn)
            self.assertNotIn(':3478:', turn)

    def test_catalog_pins_all_sixteen_families_and_uses_existing_site_cores(self):
        catalog = json.loads((Path(__file__).parents[1] / 'core-sources.json').read_text())
        self.assertEqual(len(catalog), 16)
        for system, entry in catalog.items():
            self.assertRegex(entry['commit'], '^[a-f0-9]{40}$')
            self.assertTrue(entry['automatic_install'])
            self.assertTrue(entry['repository'].startswith('https://github.com/'))
        self.assertEqual(catalog['snes']['core'], 'snes9x')
        self.assertEqual(catalog['arcade']['core'], 'mame2003_plus')
        self.assertEqual(catalog['megadrive']['core'], 'genesis_plus_gx')

    def test_fixtures_are_original_generated_content_and_have_expected_formats(self):
        self.assertEqual(FIXTURES['nes'][1]()[:4], b'NES\x1a')
        self.assertEqual(FIXTURES['cpc'][1]()[:8], b'MV - SNA')
        self.assertEqual(len(FIXTURES['cpc'][1]()), 256 + 65536)


if __name__ == '__main__':
    unittest.main()
