import hashlib
import os
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.routes.auth import get_current_user, is_admin_user
from app.core.database import get_db
from app.models.link_game import LinkGame
from app.models.user import User


router = APIRouter(prefix='/auth/link-games', tags=['link-games'])
DISK_ROOT = Path(os.getenv('LINK_GAMES_DIR', str(Path(__file__).resolve().parents[3] / 'storage' / 'link-games'))).resolve()
ADF_BYTES = 901120
# Raw ST floppy images: single/double sided, 80-82 tracks, 9-11 sectors.
ST_MIN_BYTES, ST_MAX_BYTES = 360 * 1024, 1024 * 1024
MAX_DISK_BYTES = ST_MAX_BYTES
PLATFORMS = {'amiga', 'atarist'}


def disk_suffix(platform: str, file_name: str) -> str:
    if platform == 'atarist':
        return '.msa' if file_name.lower().endswith('.msa') else '.st'
    return '.adf'


def disk_path(game: LinkGame) -> Path:
    return DISK_ROOT / f'{game.sha256}{disk_suffix(game.platform or "amiga", game.file_name)}'


def validate_disk(platform: str, name: str, data: bytes) -> None:
    lower = name.lower()
    if platform == 'amiga':
        if not lower.endswith('.adf'):
            raise HTTPException(422, 'Enter a title and choose an ADF disk file')
        if len(data) != ADF_BYTES:
            raise HTTPException(422, 'Choose a standard 880 KB ADF floppy image. Kickstart ROMs, WHDLoad archives and other file types are not accepted.')
        return
    if lower.endswith('.st'):
        if not (ST_MIN_BYTES <= len(data) <= ST_MAX_BYTES) or len(data) % 512:
            raise HTTPException(422, 'Choose a standard Atari ST floppy image (.st, 360 KB to 1 MB).')
        return
    if lower.endswith('.msa'):
        if len(data) < 10 or len(data) > ST_MAX_BYTES or data[:2] != bytes((0x0E, 0x0F)):
            raise HTTPException(422, 'This .msa file is not a valid Atari ST disk image.')
        return
    raise HTTPException(422, 'Enter a title and choose an Atari ST .st or .msa disk image')


def require_link_admin(user: User = Depends(get_current_user)) -> User:
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required to manage Link Games')
    return user


def describe(game: LinkGame) -> dict:
    described = {key: getattr(game, key) for key in ('id', 'title', 'file_name', 'sha256', 'size', 'notes')}
    described['platform'] = game.platform or 'amiga'
    return described


def find_game(game_id: str, db: Session) -> LinkGame:
    if not re.fullmatch(r'[a-f0-9]{32}', game_id):
        raise HTTPException(404, 'Link game not found')
    game = db.query(LinkGame).filter(LinkGame.id == game_id, LinkGame.published.is_(True)).first()
    if not game:
        raise HTTPException(404, 'This Link Game is no longer available')
    return game


@router.get('')
def list_link_games(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    games = db.query(LinkGame).filter(LinkGame.published.is_(True)).order_by(LinkGame.title, LinkGame.id).all()
    return {'games': [describe(game) for game in games]}


@router.get('/{game_id}/disk')
def download_link_disk(game_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    game = find_game(game_id, db)
    path = disk_path(game)
    if not path.is_file():
        raise HTTPException(404, 'This game disk is missing from server storage. Ask an admin to upload it again.')
    return FileResponse(path, media_type='application/octet-stream', filename=game.file_name,
                        headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


@router.get('/{game_id}')
def get_link_game(game_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return describe(find_game(game_id, db))


@router.post('', status_code=201)
async def upload_link_game(
    title: str = Form(..., min_length=1, max_length=120),
    notes: str = Form('', max_length=500), file: UploadFile = File(...),
    platform: str = Form('amiga'),
    db: Session = Depends(get_db), user: User = Depends(require_link_admin),
):
    title = title.strip()
    name = (file.filename or '').replace('\\', '/').split('/')[-1]
    platform = (platform or 'amiga').strip().lower()
    if platform not in PLATFORMS:
        raise HTTPException(422, 'Choose Amiga or Atari ST')
    if not title or len(name) > 240 or any(ord(c) < 32 for c in name):
        raise HTTPException(422, 'Enter a title and choose a disk file')
    try:
        data = await file.read(MAX_DISK_BYTES + 1)
    finally:
        await file.close()
    validate_disk(platform, name, data)
    checksum = hashlib.sha256(data).hexdigest()
    DISK_ROOT.mkdir(parents=True, exist_ok=True)
    target = DISK_ROOT / f'{checksum}{disk_suffix(platform, name)}'
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=DISK_ROOT, suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            output.write(data)
        temporary.replace(target)
        game = LinkGame(id=uuid.uuid4().hex, title=title, notes=notes.strip(), file_name=name,
                        sha256=checksum, size=len(data), platform=platform)
        db.add(game)
        db.commit()
        db.refresh(game)
    except Exception:
        db.rollback()
        raise
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    return describe(game)


@router.delete('/{game_id}')
def remove_link_game(game_id: str, db: Session = Depends(get_db), user: User = Depends(require_link_admin)):
    game = find_game(game_id, db)
    game.published = False
    db.commit()
    # Keep the content-addressed disk: another published entry can reference it.
    return {'removed': True}
