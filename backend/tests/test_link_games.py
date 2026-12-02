import hashlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import link_games as routes
from app.core.database import Base, get_db


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_db] = lambda: db
    actor = SimpleNamespace(id=1, username='link-uploader', role='admin')
    app.dependency_overrides[routes.get_current_user] = lambda: actor
    monkeypatch.setattr(routes, 'DISK_ROOT', tmp_path)
    with TestClient(app) as client:
        yield client, actor, tmp_path
    db.close()
    engine.dispose()


def upload(client, data=None, filename='Stunt Car Racer.adf', **fields):
    return client.post('/auth/link-games', data={'title': 'Stunt Car Racer', **fields},
                       files={'file': (filename, bytes(routes.ADF_BYTES) if data is None else data)})


def test_admin_upload_is_shared_and_download_is_exact(catalogue):
    client, actor, root = catalogue
    response = upload(client, notes='Choose Computer Link in both games.')
    assert response.status_code == 201
    game = response.json()
    assert game['sha256'] == hashlib.sha256(bytes(routes.ADF_BYTES)).hexdigest()
    assert game['notes'] == 'Choose Computer Link in both games.'
    assert set(game) == {'id', 'title', 'file_name', 'size', 'sha256', 'notes', 'platform'}
    assert game['platform'] == 'amiga'
    assert (root / f"{game['sha256']}.adf").is_file()
    actor.role = 'user'
    listed = {**game, 'cross_platform': []}
    assert client.get('/auth/link-games').json()['games'] == [listed]
    assert client.get(f"/auth/link-games/{game['id']}").json() == listed
    disk = client.get(f"/auth/link-games/{game['id']}/disk")
    assert disk.status_code == 200
    assert disk.content == bytes(routes.ADF_BYTES)
    assert disk.headers['cache-control'] == 'private, no-store'


def test_non_admin_cannot_upload_or_remove(catalogue):
    client, actor, root = catalogue
    game = upload(client).json()
    actor.role = 'user'
    assert upload(client).status_code == 403
    assert client.delete(f"/auth/link-games/{game['id']}").status_code == 403
    assert len(list(root.glob('*.adf'))) == 1


@pytest.mark.parametrize('filename,size', [
    ('kick.rom', 262144), ('kick.adf', 524288), ('game.lha', 901120),
    ('game.zip', 901120), ('game.adf', 0), ('game.adf', 901121),
])
def test_invalid_upload_does_not_publish_or_write(catalogue, filename, size):
    client, _, root = catalogue
    assert upload(client, data=bytes(size), filename=filename).status_code == 422
    assert client.get('/auth/link-games').json()['games'] == []
    assert list(root.iterdir()) == []


def test_removal_hides_game_without_deleting_another_entrys_disk(catalogue):
    client, _, root = catalogue
    first = upload(client).json()
    second = upload(client, title='Another entry').json()
    assert client.delete(f"/auth/link-games/{first['id']}").status_code == 200
    assert client.get(f"/auth/link-games/{first['id']}/disk").status_code == 404
    assert client.get('/auth/link-games').json()['games'] == [{**second, 'cross_platform': []}]
    assert client.get(f"/auth/link-games/{second['id']}/disk").status_code == 200
    assert len(list(root.glob('*.adf'))) == 1


def test_supplied_paths_never_control_storage(catalogue):
    client, _, root = catalogue
    game = upload(client, filename='C:\\private\\disk.adf').json()
    assert game['file_name'] == 'disk.adf'
    assert list(root.iterdir()) == [root / f"{game['sha256']}.adf"]
    assert client.get('/auth/link-games/not-a-valid-id/disk').status_code == 404


def test_sign_in_is_required(catalogue):
    client, _, _ = catalogue
    client.app.dependency_overrides.pop(routes.get_current_user)
    assert client.get('/auth/link-games').status_code == 401
    assert upload(client).status_code == 401


def test_blank_title_and_missing_disk_are_explained(catalogue):
    client, _, root = catalogue
    assert upload(client, title=' ').status_code == 422
    game = upload(client).json()
    (root / f"{game['sha256']}.adf").unlink()
    response = client.get(f"/auth/link-games/{game['id']}/disk")
    assert response.status_code == 404
    assert 'missing from server storage' in response.json()['detail']

ST_BYTES = 737280


def test_atari_st_disk_is_shared_and_downloaded_from_its_own_file(catalogue):
    client, actor, root = catalogue
    disk = bytes(range(256)) * (ST_BYTES // 256)
    response = upload(client, data=disk, filename='Stunt Car Racer.st', platform='atarist')
    assert response.status_code == 201
    game = response.json()
    assert game['platform'] == 'atarist'
    assert (root / f"{game['sha256']}.st").is_file()
    assert not (root / f"{game['sha256']}.adf").exists()
    actor.role = 'user'
    assert client.get(f"/auth/link-games/{game['id']}/disk").content == disk


@pytest.mark.parametrize('filename, size, platform', [
    ('game.adf', 901120, 'atarist'),        # wrong format for the platform
    ('game.st', ST_BYTES, 'amiga'),         # ST image offered as Amiga
    ('game.st', 1000, 'atarist'),           # not whole sectors / too small
    ('game.st', 2 * 1024 * 1024, 'atarist'),  # too large
    ('game.msa', 106, 'atarist'),           # no MSA header
    ('game.st', ST_BYTES, 'c64'),           # unknown platform
], ids=['adf-as-st', 'st-as-amiga', 'tiny-st', 'huge-st', 'bad-msa', 'bad-platform'])
def test_atari_st_uploads_are_validated(catalogue, filename, size, platform):
    client, _, root = catalogue
    data = bytes(size)
    assert upload(client, data=data, filename=filename, platform=platform).status_code == 422
    assert not list(root.iterdir())
    assert client.get('/auth/link-games').json()['games'] == []


def test_msa_disk_is_accepted_with_valid_header(catalogue):
    client, _, root = catalogue
    msa = bytes((0x0E, 0x0F, 0, 9, 0, 1, 0, 0, 0, 79)) + bytes(500)
    game = upload(client, data=msa, filename='Game.msa', platform='atarist').json()
    assert game['platform'] == 'atarist'
    assert (root / f"{game['sha256']}.msa").is_file()


def test_cross_platform_link_play_pairs_amiga_and_st_entries_by_title(catalogue):
    client, actor, _ = catalogue
    amiga = upload(client, title='Stunt Car Racer').json()
    st = upload(client, data=bytes(ST_BYTES), filename='scr.st', platform='atarist', title='Stunt Car Racer (1989)(Micro Style)').json()
    other = upload(client, data=bytes(range(256)) * (ST_BYTES // 256), filename='pop.st', platform='atarist', title='Populous').json()
    actor.role = 'user'
    by_id = {game['id']: game for game in client.get('/auth/link-games').json()['games']}
    assert by_id[amiga['id']]['cross_platform'] == [{'id': st['id'], 'platform': 'atarist', 'title': st['title']}]
    assert by_id[st['id']]['cross_platform'] == [{'id': amiga['id'], 'platform': 'amiga', 'title': 'Stunt Car Racer'}]
    assert by_id[other['id']]['cross_platform'] == []
    assert client.get(f"/auth/link-games/{st['id']}").json()['cross_platform'][0]['id'] == amiga['id']
    # A removed partner no longer offers Cross Platform Link Play.
    actor.role = 'admin'
    client.delete(f"/auth/link-games/{amiga['id']}")
    assert client.get(f"/auth/link-games/{st['id']}").json()['cross_platform'] == []


def test_cross_platform_key_ignores_details_but_not_real_words():
    key = routes.cross_platform_key
    assert key('Stunt Car Racer') == key('STUNT CAR RACER - Atari ST') == key('Stunt Car Racer Amiga') == key('Stunt Car Racer (1989)[a3]')
    assert key('Fast') == 'fast' and key('Last') == 'last'
