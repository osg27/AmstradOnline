"""Encrypted delivery for Developer Showcase games: at-rest encryption, ECDH key
wrapping, session ownership/entitlement/expiry and the demo allowance."""
import base64
import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('DATABASE_URL', 'sqlite://')
os.environ.setdefault('JWT_SECRET', 'protected-play-isolated-tests-not-a-real-secret')
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.api.routes import developer_showcase as routes
from app.core.database import Base, get_db
from app.models.developer_game import DeveloperGame, DeveloperProfile, DeveloperSession
from app.models.user import User
from app.protected import crypto

PLAINTEXT = b'PROTECTED-GAME-BYTES-' + os.urandom(64)
B64 = lambda data: base64.b64encode(data).decode()  # noqa: E731


def zip_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as handle:
        for name, data in entries:
            handle.writestr(name, data)
    return buffer.getvalue()


class Browser:
    """Does what the real browser does with WebCrypto, using the same primitives."""
    def __init__(self):
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.public = self.private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)

    def open(self, grant, ciphertext):
        shared = self.private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), base64.b64decode(grant['server_key'])))
        kek = HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes.fromhex(grant['session_id']),
                   info=b'osg-developer-showcase-v1').derive(shared)
        wrapped = base64.b64decode(grant['wrapped_key'])
        content_key = AESGCM(kek).decrypt(wrapped[:12], wrapped[12:], grant['session_id'].encode())
        return content_key, ciphertext


class ProtectedPlayTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, expire_on_commit=False)()
        self.admin = User(id=1, username='Admin', email='a@example.test', password_hash='x', role='admin')
        self.owner = User(id=2, username='Dev', email='d@example.test', password_hash='x')
        self.player = User(id=3, username='Player', email='p@example.test', password_hash='x')
        self.other = User(id=4, username='Other', email='o@example.test', password_hash='x')
        self.db.add_all([self.admin, self.owner, self.player, self.other, DeveloperProfile(user_id=2, enabled=True)])
        self.db.commit()
        self.user = self.owner
        app = FastAPI()
        app.include_router(routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[routes.get_current_user] = lambda: self.user
        app.dependency_overrides[routes.optional_user] = lambda: self.user
        self.client = TestClient(app)
        self.assets = tempfile.TemporaryDirectory()
        self.master = B64(os.urandom(32))
        self.env = patch.dict(os.environ, {'DEVELOPER_SHOWCASE_ENABLED': '1', 'PROTECTED_ADMIN_ONLY': '0',
                                           'DEVELOPER_ASSET_ROOT': self.assets.name, 'DEVELOPER_MASTER_KEY': self.master})
        self.env.start()
        self.game = self.upload('Game.zip', zip_bytes([('Game/Game.slave', PLAINTEXT), ('Game/data.bin', b'd' * 50)]))

    def tearDown(self):
        self.env.stop(); self.assets.cleanup(); self.db.close(); self.engine.dispose()

    def upload(self, name, data, system='amiga', demo_seconds=10, approve=True, user=None):
        self.user = user or self.owner
        response = self.client.post('/auth/developers/games', data={
            'metadata': json.dumps({'title': 'Test', 'demo_seconds': demo_seconds}), 'system': system, 'rights_confirmed': 'true'},
            files={'file': (name, data, 'application/zip')})
        self.assertEqual(response.status_code, 200, response.text)
        game = self.db.get(DeveloperGame, response.json()['id'])
        if approve:
            game.published = game.approved = True
            self.db.commit()
        return game

    def start(self, user=None, game=None, mode='demo', browser=None):
        self.user = user or self.player
        browser = browser or Browser()
        response = self.client.post(f'/auth/developers/games/{(game or self.game).id}/sessions',
                                    json={'client_key': B64(browser.public), 'mode': mode})
        return response, browser

    # ---- at rest
    def test_upload_is_encrypted_at_rest_with_no_plaintext_anywhere(self):
        files = list(Path(self.assets.name).rglob('*'))
        self.assertEqual(sorted(p.suffix for p in files if p.is_file()), ['.enc', '.json'])
        for path in files:
            if path.is_file():
                self.assertNotIn(PLAINTEXT, path.read_bytes())
                self.assertNotIn(b'Game.slave', path.read_bytes())
        self.assertFalse(any(p.name.startswith('.scratch') for p in files))

    def test_master_key_missing_or_invalid_fails_closed_without_writing(self):
        for bad in ('', 'not base64 !!', B64(b'short'), B64(b'\x00' * 32)):
            with self.subTest(bad=bad[:8]), patch.dict(os.environ, {'DEVELOPER_MASTER_KEY': bad}):
                self.user = self.owner
                response = self.client.post('/auth/developers/games', data={
                    'metadata': json.dumps({'title': 'X'}), 'system': 'amiga', 'rights_confirmed': 'true'},
                    files={'file': ('x.zip', zip_bytes([('a.adf', b'1')]), 'application/zip')})
                self.assertEqual(response.status_code, 503)
                self.assertEqual(self.client.post(f'/auth/developers/games/{self.game.id}/sessions',
                                                  json={'client_key': B64(Browser().public)}).status_code, 503)
        self.assertEqual(len([p for p in Path(self.assets.name).iterdir()]), 2)

    def test_hex_master_key_is_accepted_and_wrong_key_cannot_unwrap(self):
        replacement = os.urandom(32).hex()
        with patch.dict(os.environ, {'DEVELOPER_MASTER_KEY': replacement}):
            self.assertEqual(crypto.master_key(), bytes.fromhex(replacement))
            response, _ = self.start()
            # A regenerated key must never silently "work": existing uploads fail closed.
            self.assertEqual(response.status_code, 503)

    # ---- key exchange and decryption
    def test_browser_can_unwrap_key_and_decrypt_the_download(self):
        grant, browser = self.start()
        grant = grant.json()
        content = self.client.get(f"/auth/developers/sessions/{grant['session_id']}/content")
        self.assertEqual(content.status_code, 200)
        self.assertEqual(content.headers['cache-control'], 'no-store')
        self.assertNotIn(PLAINTEXT, content.content)
        content_key, blob = browser.open(grant, content.content)
        archive = zipfile.ZipFile(io.BytesIO(AESGCM(content_key).decrypt(blob[:12], blob[12:], crypto.BLOB_AAD)))
        self.assertEqual(archive.read('Game/Game.slave'), PLAINTEXT)
        self.assertEqual(grant['file_name'], 'Game.zip')
        self.assertNotIn('asset_key', json.dumps(grant)); self.assertNotIn(self.game.asset_key, json.dumps(grant))

    def test_a_different_browser_key_cannot_open_the_grant(self):
        grant = self.start()[0].json()
        with self.assertRaises(Exception):
            Browser().open(grant, b'')

    def test_one_games_key_cannot_decrypt_another_games_download(self):
        other = self.upload('Other.zip', zip_bytes([('b.adf', b'other')]))
        grant, browser = self.start()
        grant = grant.json()
        key, _ = browser.open(grant, b'')
        other_grant = self.start(game=other)[0].json()
        blob = self.client.get(f"/auth/developers/sessions/{other_grant['session_id']}/content").content
        with self.assertRaises(Exception):
            AESGCM(key).decrypt(blob[:12], blob[12:], crypto.BLOB_AAD)

    def test_invalid_browser_keys_are_rejected(self):
        self.user = self.player
        for key in (B64(b'\x04' + b'\x01' * 64), B64(b'x' * 65), 'not base64 ' * 10):
            response = self.client.post(f'/auth/developers/games/{self.game.id}/sessions', json={'client_key': key})
            self.assertIn(response.status_code, (422,))
        self.assertEqual(self.db.query(DeveloperSession).count(), 0)

    # ---- ownership / entitlement
    def test_other_users_and_even_admins_cannot_touch_someone_elses_session(self):
        grant = self.start()[0].json()
        sid = grant['session_id']
        for user in (self.other, self.admin, self.owner):
            self.user = user
            self.assertEqual(self.client.get(f'/auth/developers/sessions/{sid}/content').status_code, 404)
            self.assertEqual(self.client.post(f'/auth/developers/sessions/{sid}/started').status_code, 404)
            self.assertEqual(self.client.delete(f'/auth/developers/sessions/{sid}').status_code, 404)
            self.assertEqual(self.client.get(f'/auth/developers/sessions/{sid}').status_code, 404)

    def test_unapproved_or_unpublished_games_are_not_playable_by_players(self):
        hidden = self.upload('Hidden.zip', zip_bytes([('a.adf', b'1')]), approve=False)
        self.assertEqual(self.start(game=hidden)[0].status_code, 404)
        self.assertEqual(self.start(user=self.owner, game=hidden, mode='preview')[0].status_code, 200)
        self.assertEqual(self.start(user=self.admin, game=hidden, mode='preview')[0].status_code, 200)
        self.assertEqual(self.start(user=self.other, game=hidden)[0].status_code, 404)
        self.assertEqual(self.start(game=type('G', (), {'id': 'f' * 32}))[0].status_code, 404)

    def test_players_cannot_request_unlimited_preview(self):
        grant = self.start(mode='preview')[0].json()
        self.assertFalse(grant['preview'])
        self.assertEqual(grant['allowance_seconds'], 10)

    def test_only_audited_systems_can_be_played(self):
        nes = self.upload('g.nes', b'NES\x1a' + b'0' * 20, system='nes')
        response = self.start(game=nes)[0]
        self.assertEqual(response.status_code, 403)
        self.assertIn('not enabled', response.json()['detail'])

    def test_legacy_unencrypted_upload_asks_for_reupload(self):
        legacy = DeveloperGame(id='e' * 32, owner_id=2, title='Old', system='amiga', asset_key='a' * 32, asset_hash='h',
                               entrypoint='x', published=True, approved=True, demo_seconds=10)
        self.db.add(legacy); self.db.commit()
        Path(self.assets.name, 'a' * 32).mkdir()
        self.assertEqual(self.start(game=legacy)[0].status_code, 409)
        self.assertTrue(Path(self.assets.name, 'a' * 32).is_dir())  # untouched

    # ---- the clock
    def test_clock_starts_only_when_the_browser_reports_the_game_loaded(self):
        grant = self.start()[0].json()
        sid = grant['session_id']
        row = self.db.get(DeveloperSession, sid)
        self.assertIsNone(row.started_at); self.assertIsNone(row.expires_at)
        self.client.get(f'/auth/developers/sessions/{sid}/content')
        self.assertIsNone(self.db.get(DeveloperSession, sid).started_at)  # download alone does not start it
        started = self.client.post(f'/auth/developers/sessions/{sid}/started').json()
        self.assertEqual(started['status'], 'active')
        self.assertIn(started['remaining_seconds'], (9, 10))
        row = self.db.get(DeveloperSession, sid)
        self.assertIsNotNone(row.started_at)
        again = self.client.post(f'/auth/developers/sessions/{sid}/started').json()
        self.assertEqual(self.db.get(DeveloperSession, sid).started_at, row.started_at)  # idempotent, no reset
        self.assertLessEqual(again['remaining_seconds'], started['remaining_seconds'])

    def test_session_that_never_loads_times_out_and_cannot_download_or_start(self):
        sid = self.start()[0].json()['session_id']
        row = self.db.get(DeveloperSession, sid)
        row.created_at = datetime.now(timezone.utc) - timedelta(seconds=routes.STARTUP_SECONDS + 5)
        self.db.commit()
        self.assertEqual(self.client.get(f'/auth/developers/sessions/{sid}/content').status_code, 410)
        self.assertEqual(self.client.post(f'/auth/developers/sessions/{sid}/started').status_code, 410)
        self.assertEqual(self.db.get(DeveloperSession, sid).status, 'failed')

    def test_expired_session_is_invalid_everywhere(self):
        sid = self.start()[0].json()['session_id']
        self.client.post(f'/auth/developers/sessions/{sid}/started')
        row = self.db.get(DeveloperSession, sid)
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        self.db.commit()
        self.assertEqual(self.client.get(f'/auth/developers/sessions/{sid}/content').status_code, 410)
        self.assertEqual(self.client.post(f'/auth/developers/sessions/{sid}/started').status_code, 410)
        self.assertEqual(self.client.get(f'/auth/developers/sessions/{sid}').json()['status'], 'expired')

    def test_refreshing_does_not_reset_the_demo_allowance(self):
        sid = self.start()[0].json()['session_id']
        self.client.post(f'/auth/developers/sessions/{sid}/started')
        row = self.db.get(DeveloperSession, sid)
        row.started_at = datetime.now(timezone.utc) - timedelta(seconds=7)
        row.expires_at = row.started_at + timedelta(seconds=10)
        self.db.commit()
        # "Refresh": a brand-new session without ending the old one.
        second = self.start()[0].json()
        self.assertLessEqual(second['allowance_seconds'], 3)
        self.assertEqual(self.db.get(DeveloperSession, sid).status, 'ended')
        started = self.client.post(f"/auth/developers/sessions/{second['session_id']}/started").json()
        self.assertLessEqual(started['remaining_seconds'], 3)
        # Use it up and the game is closed to this player.
        row = self.db.get(DeveloperSession, second['session_id'])
        row.started_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=20)
        self.db.commit()
        self.assertEqual(self.start()[0].status_code, 403)
        # Another player still has their own allowance.
        self.assertEqual(self.start(user=self.other)[0].status_code, 200)

    def test_ending_a_session_stops_the_clock_and_invalidates_it(self):
        sid = self.start()[0].json()['session_id']
        self.client.post(f'/auth/developers/sessions/{sid}/started')
        self.assertEqual(self.client.delete(f'/auth/developers/sessions/{sid}').json()['status'], 'ended')
        self.assertEqual(self.client.get(f'/auth/developers/sessions/{sid}/content').status_code, 410)
        self.assertEqual(self.client.post(f'/auth/developers/sessions/{sid}/started').status_code, 410)

    def test_starting_a_new_session_ends_the_previous_live_one(self):
        first = self.start()[0].json()['session_id']
        self.start()
        self.assertEqual(self.db.get(DeveloperSession, first).status, 'ended')

    def test_download_count_and_abandoned_start_limits(self):
        sid = self.start()[0].json()['session_id']
        statuses = [self.client.get(f'/auth/developers/sessions/{sid}/content').status_code for _ in range(3)]
        self.assertEqual(statuses, [200, 200, 429])
        for _ in range(routes.MAX_ABANDONED_PER_HOUR):
            self.start()
        self.assertEqual(self.start()[0].status_code, 429)

    def test_unlimited_games_have_no_countdown(self):
        free = self.upload('Free.zip', zip_bytes([('a.adf', b'1')]), demo_seconds=None)
        free.demo_seconds = None; self.db.commit()
        grant = self.start(game=free)[0].json()
        self.assertIsNone(grant['allowance_seconds'])
        started = self.client.post(f"/auth/developers/sessions/{grant['session_id']}/started").json()
        self.assertIsNone(started['remaining_seconds'])

    def test_listings_expose_only_the_room_system_flag_never_storage_details(self):
        body = self.client.get('/auth/developers/games').text
        for secret in (self.game.asset_key, 'wrapped_key', self.master, 'Game.slave'):
            self.assertNotIn(secret, body)
        self.assertIn('"room_system":"amiga"', body.replace(' ', ''))


class MigrationTests(unittest.TestCase):
    def test_existing_session_table_gains_columns_and_keeps_rows(self):
        import app.main  # noqa: F401  registers every model on Base
        from sqlalchemy import inspect, text
        from app.core.migrations import ensure_runtime_columns
        engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        Base.metadata.create_all(engine)
        seed = sessionmaker(bind=engine)()
        seed.add(User(id=1, username='u', email='u@example.test', password_hash='x'))
        seed.add(DeveloperGame(id='g', owner_id=1, title='t', system='amiga', asset_key='k', asset_hash='h', entrypoint='e'))
        seed.commit(); seed.close()
        with engine.begin() as connection:
            for column in ('started_at', 'expires_at', 'ended_at', 'fetches', 'preview'):
                connection.execute(text(f'ALTER TABLE developer_sessions DROP COLUMN {column}'))
            connection.execute(text("INSERT INTO developer_sessions (id, game_id, user_id, status) VALUES ('s','g',1,'ended')"))
        ensure_runtime_columns(engine)
        ensure_runtime_columns(engine)  # idempotent
        columns = {c['name'] for c in inspect(engine).get_columns('developer_sessions')}
        self.assertTrue({'started_at', 'expires_at', 'ended_at', 'fetches', 'preview'} <= columns)
        with engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT status, fetches, preview FROM developer_sessions")).one(), ('ended', 0, 0))


if __name__ == '__main__':
    unittest.main()
