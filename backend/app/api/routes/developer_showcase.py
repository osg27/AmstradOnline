"""Developer Showcase metadata and private uploads. There is no asset GET endpoint and
no playback: developer games are listed but cannot currently be played."""
import os
import re
import uuid
import zipfile
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from app.api.routes.admin import get_current_user
from app.api.routes.auth import is_admin_user
from app.core.database import get_db
from app.models.user import User
from app.core.config import settings
from app.models.developer_game import DeveloperGame, DeveloperProfile
from app.protected.registry import CORES
from app.protected.storage import MAX_UPLOAD, delete_asset, safe_relative, store_upload


def enabled():
    value = os.getenv('DEVELOPER_SHOWCASE_ENABLED')
    return value == '1' if value is not None else settings.DEVELOPER_SHOWCASE_ENABLED


def admin_only():
    value = os.getenv('PROTECTED_ADMIN_ONLY')
    return value != '0' if value is not None else settings.PROTECTED_ADMIN_ONLY


def asset_root():
    return os.getenv('DEVELOPER_ASSET_ROOT', settings.DEVELOPER_ASSET_ROOT)


def optional_user(authorization: str | None = Header(default=None), db=Depends(get_db)):
    if not authorization:
        return None
    try:
        return get_current_user(authorization, db)
    except HTTPException:
        return None


def feature(user=Depends(optional_user)):
    # Public rollout is independent from authenticated administrator testing.
    if (admin_only() or not enabled()) and not (user and is_admin_user(user)):
        raise HTTPException(404, 'Developer Showcase is disabled')


router = APIRouter(prefix='/auth/developers', tags=['developer-showcase'], dependencies=[Depends(feature)])


class GameMetadata(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default='', max_length=4000)
    purchase_url: str = Field(default='', max_length=2048)
    demo_seconds: int | None = Field(default=300, ge=10, le=86400)
    published: bool = False

    @field_validator('purchase_url')
    @classmethod
    def purchase_link(cls, value):
        parsed = urlsplit(value)
        if value and (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password):
            raise ValueError('Purchase URL must be HTTPS without credentials')
        return value


class RoleAssignment(BaseModel):
    user_id: int | None = None
    enabled: bool = True


def clean_title(value):
    """Turn 'Chase H.Q. (1989)(Ocean Software)(en-fr).dsk' into 'Chase H.Q.'."""
    text = re.sub(r'\.(zip|dsk|adf|st|msa|d64|t64|tap|tzx|z80|sna|nes|sfc|smc|sms|gen|md|pce|lha|hdf|cdt|cue|chd|iso|rom|bin)$', '', value.strip(), flags=re.I)
    text = re.sub(r'\.(dsk|adf|d64|tap|tzx|z80|sna|nes|sfc|smc|sms|gen|md|pce|lha|hdf|cdt)$', '', text, flags=re.I)
    text = re.sub(r'\s*[\(\[][^\)\]]*[\)\]]', '', text).replace('_', ' ')
    return re.sub(r'\s+', ' ', text).strip() or value.strip()


def developer(user, db):
    profile = db.get(DeveloperProfile, user.id)
    return bool(profile and profile.enabled)


def require_developer(user=Depends(get_current_user), db=Depends(get_db)):
    if not (is_admin_user(user) or developer(user, db)):
        raise HTTPException(403, 'Developer role required')
    return user


def serialize(game):
    # Deliberately no asset key/hash, entrypoint or internal worker paths.
    return {key: getattr(game, key) for key in (
        'id', 'title', 'system', 'description', 'purchase_url', 'demo_seconds', 'published', 'approved')}


def owned_game(game_id, user, db):
    game = db.get(DeveloperGame, game_id)
    if not game or (game.owner_id != user.id and not is_admin_user(user)):
        raise HTTPException(404, 'Game not found')
    return game


@router.get('/me')
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {'developer': developer(user, db) or is_admin_user(user), 'admin': is_admin_user(user)}


@router.post('/role')
def assign_role(body: RoleAssignment, user=Depends(get_current_user), db=Depends(get_db)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    target = body.user_id if body.user_id is not None else user.id
    if not db.get(User, target):
        raise HTTPException(404, 'User not found')
    profile = db.get(DeveloperProfile, target)
    if not profile:
        profile = DeveloperProfile(user_id=target)
        db.add(profile)
    profile.enabled = body.enabled
    db.commit()
    return {'user_id': target, 'developer': profile.enabled}


@router.get('/systems')
def systems():
    return {'systems': [{'system': key, 'name': value[0], 'extensions': value[2]} for key, value in CORES.items()]}


@router.get('/games')
def public_games(db=Depends(get_db)):
    return {'games': [serialize(g) for g in db.query(DeveloperGame).filter_by(published=True, approved=True).all()]}


@router.get('/portal')
def portal(user=Depends(require_developer), db=Depends(get_db)):
    return {'games': [serialize(g) for g in db.query(DeveloperGame).filter_by(owner_id=user.id).all()]}


@router.post('/games')
def upload_game(metadata: str = Form(..., max_length=10000), system: str = Form(...),
                entrypoint: str = Form('', max_length=512), rights_confirmed: bool = Form(False),
                file: UploadFile = File(...), user=Depends(require_developer), db=Depends(get_db)):
    if system not in CORES or not (rights_confirmed or is_admin_user(user)):
        raise HTTPException(422, 'Select a supported system and confirm upload rights')
    try:
        body = GameMetadata.model_validate_json(metadata)
        body.title = clean_title(body.title)[:120]
        if entrypoint:
            safe_relative(entrypoint)
    except ValueError:
        raise HTTPException(422, 'Invalid game metadata') from None
    file.file.seek(0, 2)
    length = file.file.tell()
    file.file.seek(0)
    if length > MAX_UPLOAD:
        raise HTTPException(413, 'Upload exceeds 128 MiB')
    try:
        asset = store_upload(file.file, file.filename or 'game.zip', asset_root(), entrypoint, CORES[system][2],
                             nested_zip=system == 'arcade' and not entrypoint)
    except zipfile.BadZipFile:
        raise HTTPException(422, 'That is not a valid ZIP archive') from None
    except ValueError as error:
        raise HTTPException(422, str(error)[:200]) from None
    except OSError:
        raise HTTPException(503, 'Private game storage is unavailable') from None
    game = DeveloperGame(id=uuid.uuid4().hex, owner_id=user.id, system=system,
                         asset_key=asset['key'], asset_hash=asset['sha256'], entrypoint=asset.get('entrypoint', entrypoint),
                         **body.model_dump())
    db.add(game)
    try:
        db.commit()
    except Exception:
        db.rollback()
        delete_asset(asset_root(), asset['key'])
        raise
    return serialize(game)


@router.put('/games/{game_id}')
def edit_game(game_id: str, body: GameMetadata, user=Depends(require_developer), db=Depends(get_db)):
    game = owned_game(game_id, user, db)
    for key, value in body.model_dump().items():
        setattr(game, key, value)
    game.approved = False  # Publication and commercial links require re-review.
    db.commit()
    return serialize(game)


@router.get('/admin/games')
def review_games(user=Depends(get_current_user), db=Depends(get_db)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    return {'games': [serialize(g) for g in db.query(DeveloperGame).all()]}


@router.post('/games/{game_id}/approve')
def approve_game(game_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    game = owned_game(game_id, user, db)
    game.approved = True
    db.commit()
    return serialize(game)
