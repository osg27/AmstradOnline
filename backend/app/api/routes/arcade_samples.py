"""Shared MAME sample zips, stored once on the server for every arcade game.

Games load samples by set name (for example Pole Position 2 needs ``polepos``), and the browser
emulator needs the zip in its own filesystem, so a launching game fetches only the set it uses.
There is deliberately no public listing or bulk download: players can only request a set by name,
the name must be on the allow-list generated from the mame2003-plus metadata, and they must be
signed in. Admins upload in chunks because the proxy caps request bodies at ~260 MB while some
sets (Final Fight, Moonwalker, Double Dragon) are over 300 MB.
"""
import json
import os
import re
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.api.routes.admin import require_admin
from app.api.routes.auth import get_current_user
from app.models.user import User

router = APIRouter(prefix="/arcade/samples", tags=["arcade-samples"])

SAMPLES_DIR = Path(os.getenv(
    "ARCADE_SAMPLES_DIR", Path(__file__).resolve().parents[2] / "storage" / "arcade_samples",
))
SETS_PATH = Path(__file__).resolve().parents[2] / "data" / "arcade_sample_sets.json"
MAX_CHUNK_BYTES = 64 * 1024 * 1024
MAX_SET_BYTES = 1024 * 1024 * 1024
SET_NAME = re.compile(r"^[a-z0-9_]{1,32}$")

_known_sets: frozenset[str] | None = None


def known_sets() -> frozenset[str]:
    global _known_sets
    if _known_sets is None:
        _known_sets = frozenset(json.loads(SETS_PATH.read_text(encoding="utf-8")))
    return _known_sets


def set_path(name: str) -> Path:
    return SAMPLES_DIR / f"{name}.zip"


def validated_set_name(name: str) -> str:
    name = name.lower()
    if not SET_NAME.match(name) or name not in known_sets():
        raise HTTPException(status_code=404, detail="Unknown sample set")
    return name


@router.get("/admin/list")
def list_samples(_admin: User = Depends(require_admin)):
    """Which allow-listed sets are on the server (admin only)."""
    stored = {path.stem: path.stat().st_size for path in SAMPLES_DIR.glob("*.zip")} if SAMPLES_DIR.is_dir() else {}
    return {
        "known": sorted(known_sets()),
        "stored": [{"name": name, "size": size} for name, size in sorted(stored.items())],
    }


@router.post("/admin/{name}/chunk")
async def upload_chunk(
    name: str,
    request: Request,
    index: int,
    total: int,
    _admin: User = Depends(require_admin),
):
    """Receive one raw chunk of a sample zip. The final chunk validates and publishes the set."""
    name = validated_set_name(name)
    if total < 1 or total > 100 or index < 0 or index >= total:
        raise HTTPException(status_code=400, detail="Invalid chunk position")
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    partial = SAMPLES_DIR / f"{name}.partial"
    if index == 0:
        partial.unlink(missing_ok=True)
    elif not partial.is_file():
        raise HTTPException(status_code=409, detail="Upload out of order; start again from the first chunk")
    written = 0
    try:
        with partial.open("ab") as output:
            async for piece in request.stream():
                written += len(piece)
                if written > MAX_CHUNK_BYTES:
                    raise HTTPException(status_code=413, detail="Chunk is too large")
                output.write(piece)
        if partial.stat().st_size > MAX_SET_BYTES:
            raise HTTPException(status_code=413, detail="Sample set is too large")
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    if index < total - 1:
        return {"name": name, "complete": False, "received": partial.stat().st_size}
    if not zipfile.is_zipfile(partial):
        partial.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"{name}.zip is not a valid ZIP file")
    size = partial.stat().st_size
    partial.replace(set_path(name))
    return {"name": name, "complete": True, "size": size}


@router.delete("/admin/{name}")
def delete_sample(name: str, _admin: User = Depends(require_admin)):
    name = validated_set_name(name)
    existed = set_path(name).is_file()
    set_path(name).unlink(missing_ok=True)
    return {"name": name, "deleted": existed}


@router.get("/{name}.zip")
def get_sample(name: str, _user: User = Depends(get_current_user)):
    """Serve one sample set to a signed-in player who is launching a game that uses it."""
    name = validated_set_name(name)
    target = set_path(name)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Sample set not available")
    return FileResponse(
        target,
        media_type="application/zip",
        filename=f"{name}.zip",
        headers={"Cache-Control": "private, max-age=86400"},
    )
