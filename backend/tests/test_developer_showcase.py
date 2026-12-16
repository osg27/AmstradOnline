"""Protected playback security: isolated DB, synthetic packages, mocked worker."""
import io
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('DATABASE_URL', 'sqlite://')
os.environ.setdefault('JWT_SECRET', 'showcase-isolated-tests-not-a-real-secret')
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.api.routes import developer_showcase as routes
from app.core.database import Base, get_db
from app.models.user import User
from app.models.developer_game import DeveloperGame, DeveloperProfile, DeveloperSession
from app.protected.registry import CORES, GATES, approved_build
from app.protected.protocol import input_event
from app.protected.storage import package_zip, safe_relative


def archive(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as handle:
        for name, data in entries:
            handle.writestr(name, data)
    buffer.seek(0)
    return buffer


class PackagingTests(unittest.TestCase):
    def test_detects_launch_file_without_a_typed_entrypoint(self):
        with tempfile.TemporaryDirectory() as root:
            result = package_zip(archive([('folder/game.dsk', b'disk'), ('ReadMe', b'notes')]), root, '', ('dsk',))
            self.assertEqual(result['entrypoint'], 'folder/game.dsk')
        with tempfile.TemporaryDirectory() as root:
            result = package_zip(archive([('Game/Game.slave', b'loader'), ('Game/data/image.bin', b'graphics')]), root, '', ('slave', 'bin'))
            self.assertEqual(result['entrypoint'], 'Game/Game.slave')
        with tempfile.TemporaryDirectory() as root:
            result = package_zip(archive([('Disk 1.adf', b'1'), ('Disk 2.adf', b'2')]), root, '', ('adf', 'm3u'))
            self.assertTrue(result['entrypoint'].endswith('.m3u'))
            self.assertEqual(Path(root, result['key'], result['entrypoint']).read_text(), 'Disk 1.adf\nDisk 2.adf\n')

    def test_ambiguous_upload_does_not_guess_a_random_game(self):
        with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
            package_zip(archive([('one.nes', b'1'), ('two.nes', b'2')]), root, '', ('nes',))

    def test_preserves_all_game_assets_and_has_no_download_copy(self):
        with tempfile.TemporaryDirectory() as root:
            result = package_zip(archive([('Odyssey/Odyssey.slave', b'loader'),
                ('Odyssey/data/MapGFX/TitleScreenIV.bin', b'graphics')]), root, 'Odyssey/Odyssey.slave', ('slave',))
            files = Path(root, result['key'])
            self.assertEqual((files / 'Odyssey/data/MapGFX/TitleScreenIV.bin').read_bytes(), b'graphics')
            self.assertFalse(any(p.suffix == '.zip' for p in files.rglob('*')))

    def test_rejects_traversal_links_duplicates_and_reserved_paths(self):
        for name in ('../escape.nes', '/escape.nes', 'C:/escape.nes', 'a\\game.nes', 'a/../game.nes', '.osg-manifest.json', 'core_libretro.so'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as root:
                with self.assertRaises(ValueError):
                    package_zip(archive([(name, b'test')]), root, name, ('nes',))
                self.assertFalse(list(Path(root).iterdir()))
        link = zipfile.ZipInfo('game.nes')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
            package_zip(archive([(link, b'/etc/passwd')]), root, 'game.nes', ('nes',))
        with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
            package_zip(archive([('Game.nes', b'1'), ('game.nes', b'2')]), root, 'game.nes', ('nes',))

    def test_descriptors_cannot_reference_host_or_missing_files(self):
        for ref in ('../secret.bin', '/etc/passwd', 'https://bad.example/game.bin', 'missing.bin'):
            with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
                package_zip(archive([('game.cue', f'FILE "{ref}" BINARY'.encode())]), root, 'game.cue', ('cue',))

    def test_all_sixteen_systems_require_explicit_qualified_build(self):
        self.assertEqual(len(CORES), 16)
        with tempfile.TemporaryDirectory() as root:
            for system in CORES:
                with self.subTest(system=system), self.assertRaises(ValueError):
                    approved_build(system, {}, root)

    def test_core_hash_and_all_qualification_flags_are_required(self):
        import hashlib
        with tempfile.TemporaryDirectory() as root:
            data = b'synthetic operator test binary'
            Path(root, 'test_libretro.so').write_bytes(data)
            entry = dict(library='test_libretro.so', sha256=hashlib.sha256(data).hexdigest(), reviewer='tester', evidence='test report')
            entry.update({gate: True for gate in GATES})
            self.assertIn('path', approved_build('nes', {'nes': entry}, root))
            for gate in GATES:
                with self.assertRaises(ValueError):
                    approved_build('nes', {'nes': {**entry, gate: False}}, root)
            Path(root, 'test_libretro.so').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                approved_build('nes', {'nes': entry}, root)

    def test_private_admin_core_scope_does_not_enable_public_commercial_use(self):
        import hashlib
        with tempfile.TemporaryDirectory() as root:
            Path(root, 'test_libretro.so').write_bytes(b'fixture')
            entry = dict(library='test_libretro.so', sha256=hashlib.sha256(b'fixture').hexdigest(),
                         reviewer='test', evidence='test', admin_test_only=True)
            entry.update({gate: True for gate in GATES})
            entry['commercial_use_approved'] = False
            with self.assertRaises(ValueError):
                approved_build('nes', {'nes': entry}, root)
            self.assertIn('path', approved_build('nes', {'nes': entry}, root, allow_admin_test=True))

    def test_input_protocol_is_bounded_and_not_a_command_channel(self):
        self.assertEqual(len(input_event({'type': 'key', 'key': 97, 'down': 1})), 16)
        self.assertEqual(len(input_event({'type': 'pad', 'port': 0, 'buttons': 256, 'axis': 0, 'value': -32767})), 32)
        for message in ({'type': 'load', 'path': '/content/game'}, {'type': 'release', 'command': 'dump'},
                        {'type': 'mouse', 'x': 999999, 'y': 0, 'buttons': 0},
                        {'type': 'key', 'key': True, 'down': 1}, {'type': 'key', 'key': 324, 'down': 1}):
            with self.assertRaises(ValueError):
                input_event(message)


class APITests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, expire_on_commit=False)()
        self.admin = User(id=1, username='TestAdmin', email='admin@example.test', password_hash='unused', role='admin')
        self.owner = User(id=2, username='Developer', email='dev@example.test', password_hash='unused')
        self.other = User(id=3, username='Player', email='player@example.test', password_hash='unused')
        self.db.add_all([self.admin, self.owner, self.other, DeveloperProfile(user_id=2, enabled=True)])
        self.game = DeveloperGame(id='a'*32, owner_id=2, title='Synthetic test', system='nes', description='', purchase_url='https://example.test/buy', demo_seconds=10,
                                  asset_key='b'*32, asset_hash='c'*64, entrypoint='secret/game.nes', approved=False, published=False)
        self.db.add(self.game)
        self.db.add(DeveloperSession(id='d'*32, game_id='a'*32, user_id=2, status='starting'))
        self.db.commit()
        self.user = self.owner
        app = FastAPI()
        app.include_router(routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[routes.get_current_user] = lambda: self.user
        app.dependency_overrides[routes.optional_user] = lambda: self.user
        self.client = TestClient(app)
        self.enabled = patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '1', 'PROTECTED_ADMIN_ONLY': '0'})
        self.enabled.start()
        self.worker = patch.object(routes.worker, 'call')
        self.call = self.worker.start()

    def tearDown(self):
        self.worker.stop(); self.enabled.stop(); self.db.close(); self.engine.dispose()

    def test_disabled_by_default_and_no_asset_route(self):
        with patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '0'}):
            self.assertEqual(self.client.get('/auth/developers/games').status_code, 404)
        for path in ('assets/' + 'b'*32, 'games/' + 'a'*32 + '/download', 'sessions/' + 'd'*32 + '/state'):
            self.assertEqual(self.client.get('/auth/developers/' + path).status_code, 404)
        self.call.assert_not_called()

    def test_admin_testing_works_with_public_rollout_disabled(self):
        with patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '0'}):
            self.user = self.admin
            self.assertEqual(self.client.get('/auth/developers/me').status_code, 200)
            self.assertEqual(self.client.post('/auth/developers/role', json={}).status_code, 200)
            self.assertEqual(self.client.get('/auth/developers/portal').status_code, 200)
            self.call.return_value = {'cores': [{'available': False}]}
            health = self.client.get('/auth/developers/admin/health').json()
            self.assertFalse(health['public_enabled'])
            self.assertTrue(health['reachable'])
            for user in (self.owner, self.other, None):
                self.user = user
                self.assertEqual(self.client.get('/auth/developers/games').status_code, 404)

    def test_admin_only_mode_blocks_every_non_admin_even_if_public_flag_is_set(self):
        with patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '1', 'PROTECTED_ADMIN_ONLY': '1'}):
            self.user = self.owner
            self.assertEqual(self.client.get('/auth/developers/games').status_code, 404)
            self.assertEqual(self.client.post('/auth/developers/sessions', json={'game_id': 'a'*32}).status_code, 404)
            self.user = self.admin
            self.assertEqual(self.client.get('/auth/developers/me').status_code, 200)

    def test_admin_health_reports_missing_worker_without_claiming_playback_ready(self):
        from fastapi import HTTPException
        self.user = self.admin
        self.call.side_effect = HTTPException(503, 'Protected worker unavailable')
        body = self.client.get('/auth/developers/admin/health').json()
        self.assertFalse(body['reachable'])
        self.assertEqual(body['ready_systems'], 0)

    def test_player_cannot_self_assign_or_upload_or_see_private_game(self):
        self.user = self.other
        self.assertEqual(self.client.post('/auth/developers/role', json={}).status_code, 403)
        self.assertEqual(self.client.get('/auth/developers/portal').status_code, 403)
        self.assertEqual(self.client.get('/auth/developers/games').json()['games'], [])
        self.assertEqual(self.client.post('/auth/developers/sessions', json={'game_id': 'a'*32}).status_code, 404)
        self.call.assert_not_called()

    def test_admin_can_assign_self_without_losing_admin_role(self):
        self.user = self.admin
        self.assertEqual(self.client.post('/auth/developers/role', json={}).status_code, 200)
        self.assertEqual(self.client.get('/auth/developers/me').json(), {'developer': True, 'admin': True})
        self.assertEqual(self.admin.role, 'admin')

    def test_logged_in_admin_can_upload_without_entering_user_id_or_launch_path(self):
        import json
        self.user = self.admin
        self.call.return_value = {'key': 'e'*32, 'sha256': 'f'*64, 'entrypoint': 'auto/game.nes'}
        response = self.client.post('/auth/developers/games', data={
            'metadata': json.dumps({'title': 'Test'}), 'system': 'nes', 'rights_confirmed': 'true',
        }, files={'file': ('test.zip', archive([('auto/game.nes', b'test')]).read(), 'application/zip')})
        self.assertEqual(response.status_code, 200, response.text)
        game = self.db.get(DeveloperGame, response.json()['id'])
        self.assertEqual(game.owner_id, self.admin.id)
        self.assertEqual(game.entrypoint, 'auto/game.nes')

    def test_cross_session_status_signaling_and_stop_are_denied_even_for_admin(self):
        for user in (self.other, self.admin):
            self.user = user
            self.assertEqual(self.client.get('/auth/developers/sessions/' + 'd'*32).status_code, 404)
            self.assertEqual(self.client.post('/auth/developers/sessions/' + 'd'*32 + '/offer', json={'type': 'offer', 'sdp': 'test'}).status_code, 404)
            self.assertEqual(self.client.delete('/auth/developers/sessions/' + 'd'*32).status_code, 404)
        self.call.assert_not_called()

    def test_public_metadata_never_contains_original_content_or_storage_identifiers(self):
        self.game.published = self.game.approved = True
        self.db.commit()
        body = self.client.get('/auth/developers/games').text
        for secret in ('asset_key', 'asset_hash', 'entrypoint', 'secret/game.nes', 'b'*32):
            self.assertNotIn(secret, body)

    def test_unqualified_core_does_not_fall_back_to_browser(self):
        from fastapi import HTTPException
        self.call.side_effect = HTTPException(503, 'Not qualified')
        response = self.client.post('/auth/developers/sessions', json={'game_id': 'a'*32})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('bytes', response.text)
        self.assertNotIn('launcher', response.text)

    def test_unlimited_and_purchase_url_validation(self):
        payload = {'title': 'Test', 'purchase_url': 'javascript:alert(1)', 'demo_seconds': None}
        self.assertEqual(self.client.put('/auth/developers/games/' + 'a'*32, json=payload).status_code, 422)
        payload['purchase_url'] = 'https://example.test/buy'
        response = self.client.put('/auth/developers/games/' + 'a'*32, json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['demo_seconds'])

    def test_owner_can_upload_zip_but_never_emulator_core(self):
        self.call.return_value = {'key': 'e'*32, 'sha256': 'f'*64}
        import json
        data = {'metadata': json.dumps({'title': 'My test', 'demo_seconds': 10}), 'entrypoint': 'game.nes', 'system': 'nes', 'rights_confirmed': 'true'}
        response = self.client.post('/auth/developers/games', data=data, files={'file': ('test.zip', archive([('game.nes', b'test')]).read(), 'application/zip')})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('asset_key', response.text)
        self.assertEqual(self.call.call_args.args[:2], ('POST', '/assets'))
        data['system'] = 'custom-core.so'
        self.assertEqual(self.client.post('/auth/developers/games', data=data, files={'file': ('test.zip', b'test')}).status_code, 422)


if __name__ == '__main__':
    unittest.main()
