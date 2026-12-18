"""Developer Showcase: isolated DB, synthetic packages, private uploads."""
import base64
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
from app.models.developer_game import DeveloperGame, DeveloperProfile
from app.protected.registry import CORES
from app.protected.storage import package_zip, safe_relative, store_upload
from app.models.developer_game import DeveloperSession


MASTER = base64.b64encode(os.urandom(32)).decode()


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
        self.assets = tempfile.TemporaryDirectory()
        self.root = patch.dict(os.environ, {'DEVELOPER_ASSET_ROOT': self.assets.name, 'DEVELOPER_MASTER_KEY': MASTER})
        self.root.start()

    def tearDown(self):
        self.root.stop(); self.assets.cleanup(); self.enabled.stop(); self.db.close(); self.engine.dispose()

    def test_disabled_by_default_and_no_asset_route(self):
        with patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '0'}):
            self.assertEqual(self.client.get('/auth/developers/games').status_code, 404)
        for path in ('assets/' + 'b'*32, 'games/' + 'a'*32 + '/download'):
            self.assertEqual(self.client.get('/auth/developers/' + path).status_code, 404)

    def test_admin_testing_works_with_public_rollout_disabled(self):
        with patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '0'}):
            self.user = self.admin
            self.assertEqual(self.client.get('/auth/developers/me').status_code, 200)
            self.assertEqual(self.client.post('/auth/developers/role', json={}).status_code, 200)
            self.assertEqual(self.client.get('/auth/developers/portal').status_code, 200)
            for user in (self.owner, self.other, None):
                self.user = user
                self.assertEqual(self.client.get('/auth/developers/games').status_code, 404)

    def test_admin_only_mode_blocks_every_non_admin_even_if_public_flag_is_set(self):
        with patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '1', 'PROTECTED_ADMIN_ONLY': '1'}):
            self.user = self.owner
            self.assertEqual(self.client.get('/auth/developers/games').status_code, 404)
            self.user = self.admin
            self.assertEqual(self.client.get('/auth/developers/me').status_code, 200)

    def test_player_cannot_self_assign_or_upload_or_see_private_game(self):
        self.user = self.other
        self.assertEqual(self.client.post('/auth/developers/role', json={}).status_code, 403)
        self.assertEqual(self.client.get('/auth/developers/portal').status_code, 403)
        self.assertEqual(self.client.get('/auth/developers/games').json()['games'], [])

    def test_admin_can_assign_self_without_losing_admin_role(self):
        self.user = self.admin
        self.assertEqual(self.client.post('/auth/developers/role', json={}).status_code, 200)
        self.assertEqual(self.client.get('/auth/developers/me').json(), {'developer': True, 'admin': True})
        self.assertEqual(self.admin.role, 'admin')

    def test_logged_in_admin_can_upload_without_entering_user_id_or_launch_path(self):
        import json
        self.user = self.admin
        response = self.client.post('/auth/developers/games', data={
            'metadata': json.dumps({'title': 'Test', 'ai_use': 'none'}), 'system': 'nes', 'rights_confirmed': 'true',
        }, files={'file': ('test.zip', archive([('auto/game.nes', b'test')]).read(), 'application/zip')})
        self.assertEqual(response.status_code, 200, response.text)
        game = self.db.get(DeveloperGame, response.json()['id'])
        self.assertEqual(game.owner_id, self.admin.id)
        self.assertEqual(game.entrypoint, 'auto/game.nes')
        self.assertTrue(Path(self.assets.name, game.asset_key + '.enc').is_file())
        self.assertFalse(Path(self.assets.name, game.asset_key).exists())  # no plaintext package tree

    def test_admins_are_told_how_many_games_wait_for_review(self):
        for user in (self.owner, self.other):
            self.user = user
            self.assertEqual(self.client.get('/auth/developers/admin/pending').status_code, 403)
        self.user = self.admin
        self.assertEqual(self.client.get('/auth/developers/admin/pending').json(), {'count': 1})
        self.assertEqual(self.client.post('/auth/developers/games/' + 'a'*32 + '/approve').status_code, 200)
        self.assertEqual(self.client.get('/auth/developers/admin/pending').json(), {'count': 0})

    def test_admin_can_give_and_remove_the_developer_role_for_another_user(self):
        self.user = self.admin
        response = self.client.post('/auth/developers/role', json={'user_id': self.other.id, 'enabled': True})
        self.assertEqual(response.status_code, 200, response.text)
        self.user = self.other
        self.assertEqual(self.client.get('/auth/developers/me').json(), {'developer': True, 'admin': False})
        self.assertEqual(self.client.get('/auth/developers/portal').status_code, 200)
        self.user = self.admin
        self.client.post('/auth/developers/role', json={'user_id': self.other.id, 'enabled': False})
        self.user = self.other
        self.assertEqual(self.client.get('/auth/developers/me').json(), {'developer': False, 'admin': False})

    def test_public_metadata_never_contains_original_content_or_storage_identifiers(self):
        self.game.published = self.game.approved = True
        self.db.commit()
        body = self.client.get('/auth/developers/games').text
        for secret in ('asset_key', 'asset_hash', 'entrypoint', 'secret/game.nes', 'b'*32):
            self.assertNotIn(secret, body)

    def test_unlimited_and_purchase_url_validation(self):
        payload = {'title': 'Test', 'purchase_url': 'javascript:alert(1)', 'demo_seconds': None}
        self.assertEqual(self.client.put('/auth/developers/games/' + 'a'*32, json=payload).status_code, 422)
        payload['purchase_url'] = 'https://example.test/buy'
        response = self.client.put('/auth/developers/games/' + 'a'*32, json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['demo_seconds'])

    def test_owner_can_upload_zip_but_never_emulator_core(self):
        import json
        data = {'metadata': json.dumps({'title': 'My test', 'demo_seconds': 10, 'ai_use': 'none'}), 'entrypoint': 'game.nes', 'system': 'nes', 'rights_confirmed': 'true'}
        response = self.client.post('/auth/developers/games', data=data, files={'file': ('test.zip', archive([('game.nes', b'test')]).read(), 'application/zip')})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('asset_key', response.text)
        self.assertEqual(sorted(p.suffix for p in Path(self.assets.name).iterdir()), ['.enc', '.json'])
        data['system'] = 'custom-core.so'
        self.assertEqual(self.client.post('/auth/developers/games', data=data, files={'file': ('test.zip', b'test')}).status_code, 422)

    def test_bare_file_upload_is_wrapped_and_unsupported_sessions_are_gone(self):
        import json
        self.user = self.admin
        response = self.client.post('/auth/developers/games', data={'metadata': json.dumps({'title': 'Bare', 'ai_use': 'none'}), 'system': 'nes', 'rights_confirmed': 'true'},
                                    files={'file': ('bare.nes', b'rom', 'application/octet-stream')})
        self.assertEqual(response.status_code, 200, response.text)
        game = self.db.get(DeveloperGame, response.json()['id'])
        self.assertEqual(game.entrypoint, 'bare.nes')
        for method, path in (('post', 'sessions'), ('get', 'cores'), ('get', 'admin/health'), ('get', 'admin/sessions')):
            self.assertEqual(getattr(self.client, method)('/auth/developers/' + path).status_code in (404, 405), True)

    def test_ai_use_must_be_declared_and_is_kept_on_edit(self):
        import json
        self.user = self.admin
        def post(meta):
            return self.client.post('/auth/developers/games', data={'metadata': json.dumps(meta), 'system': 'nes', 'rights_confirmed': 'true'},
                                    files={'file': ('a.nes', b'rom', 'application/octet-stream')})
        self.assertEqual(post({'title': 'No answer'}).status_code, 422)
        self.assertEqual(post({'title': 'Bad', 'ai_use': 'lots'}).status_code, 422)
        made = post({'title': 'Honest', 'ai_use': 'assisted'})
        self.assertEqual(made.status_code, 200, made.text)
        self.assertEqual(made.json()['ai_use'], 'assisted')
        kept = self.client.put(f"/auth/developers/games/{made.json()['id']}", json={'title': 'Honest'})
        self.assertEqual(kept.json()['ai_use'], 'assisted')
        changed = self.client.put(f"/auth/developers/games/{made.json()['id']}", json={'title': 'Honest', 'ai_use': 'created'})
        self.assertEqual(changed.json()['ai_use'], 'created')

    def test_systems_list_and_invalid_package_is_rejected_cleanly(self):
        import json
        self.assertEqual(len(self.client.get('/auth/developers/systems').json()['systems']), 16)
        response = self.client.post('/auth/developers/games', data={'metadata': json.dumps({'title': 'Bad', 'ai_use': 'none'}), 'system': 'nes', 'rights_confirmed': 'true'},
                                    files={'file': ('bad.zip', b'not a zip at all', 'application/zip')})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(list(Path(self.assets.name).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
