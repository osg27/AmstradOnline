import io
import json
import zipfile

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.routes import arcade_samples
from app.api.routes.admin import require_admin
from app.api.routes.auth import get_current_user


def make_zip(payload=b"wav-bytes"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("jump.wav", payload)
    return buffer.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(arcade_samples, "SAMPLES_DIR", tmp_path)
    app = FastAPI()
    app.include_router(arcade_samples.router)
    state = {"signed_in": True, "admin": True}

    def current_user():
        if not state["signed_in"]:
            raise HTTPException(status_code=401, detail="Not signed in")
        return object()

    def admin_user():
        if not state["admin"]:
            raise HTTPException(status_code=403, detail="Admin only")
        return object()

    app.dependency_overrides[get_current_user] = current_user
    app.dependency_overrides[require_admin] = admin_user
    test_client = TestClient(app)
    test_client.state = state
    return test_client


def upload(client, name, data, chunk=40):
    pieces = [data[i:i + chunk] for i in range(0, len(data), chunk)] or [b""]
    response = None
    for index, piece in enumerate(pieces):
        response = client.post(f"/arcade/samples/admin/{name}/chunk?index={index}&total={len(pieces)}", content=piece)
        assert response.status_code == 200, response.text
    return response


def test_allow_list_covers_games_with_shared_sets():
    sets = arcade_samples.known_sets()
    assert {"polepos", "dkong", "rallyx", "ffight"} <= sets
    games = json.loads((arcade_samples.SETS_PATH.parent.parent.parent.parent / "frontend" / "src" / "data" / "arcadeSampleSets.json").read_text())
    assert games["polepos2"][0] == "polepos"
    assert games["radarscp"][0] == "dkong"
    assert all(name in sets for names in games.values() for name in names)


def test_chunked_upload_then_download(client):
    data = make_zip(b"x" * 500)
    assert upload(client, "dkong", data).json() == {"name": "dkong", "complete": True, "size": len(data)}
    response = client.get("/arcade/samples/dkong.zip")
    assert response.status_code == 200
    assert response.content == data
    assert "private" in response.headers["cache-control"]
    assert not list(arcade_samples.SAMPLES_DIR.glob("*.partial"))
    listing = client.get("/arcade/samples/admin/list").json()
    assert listing["stored"] == [{"name": "dkong", "size": len(data)}]


def test_unknown_or_malformed_names_are_rejected(client):
    for name in ("notaset", "..%2Fetc", "DKONG!"):
        assert client.get(f"/arcade/samples/{name}.zip").status_code == 404
        assert client.post(f"/arcade/samples/admin/{name}/chunk?index=0&total=1", content=b"x").status_code in (404, 405)


def test_missing_set_is_404_not_an_error_page(client):
    assert client.get("/arcade/samples/dkong.zip").status_code == 404


def test_invalid_zip_is_discarded(client):
    response = client.post("/arcade/samples/admin/dkong/chunk?index=0&total=1", content=b"not a zip")
    assert response.status_code == 400
    assert client.get("/arcade/samples/dkong.zip").status_code == 404
    assert not list(arcade_samples.SAMPLES_DIR.iterdir())


def test_out_of_order_chunk_is_refused(client):
    assert client.post("/arcade/samples/admin/dkong/chunk?index=1&total=2", content=b"x").status_code == 409


def test_restarting_upload_replaces_partial_data(client):
    client.post("/arcade/samples/admin/dkong/chunk?index=0&total=2", content=b"stale")
    data = make_zip()
    assert upload(client, "dkong", data).json()["complete"] is True


def test_only_admins_upload_and_players_must_be_signed_in(client):
    client.state["admin"] = False
    assert client.post("/arcade/samples/admin/dkong/chunk?index=0&total=1", content=make_zip()).status_code == 403
    assert client.get("/arcade/samples/admin/list").status_code == 403
    client.state["admin"] = True
    upload(client, "dkong", make_zip())
    client.state["admin"] = False
    assert client.get("/arcade/samples/dkong.zip").status_code == 200  # any signed-in player
    client.state["signed_in"] = False
    assert client.get("/arcade/samples/dkong.zip").status_code == 401


def test_admin_can_delete(client):
    upload(client, "dkong", make_zip())
    assert client.delete("/arcade/samples/admin/dkong").json() == {"name": "dkong", "deleted": True}
    assert client.get("/arcade/samples/dkong.zip").status_code == 404
