"""Developer Showcase metadata and private uploads. There is no asset GET endpoint and
no playback: developer games are listed but cannot currently be played."""
import base64
import binascii
import os
import re
import uuid
from typing import Literal
import zipfile
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.api.routes.admin import get_current_user
from app.api.routes.auth import is_admin_user
from app.core.database import get_db
from app.models.user import User
from app.core.config import settings
from app.models.developer_game import DeveloperGame, DeveloperProfile, DeveloperSession
from app.protected import crypto
from app.protected.registry import CORES
from app.protected.storage import (MAX_UPLOAD, artwork_file, delete_asset, encrypted_asset, prepare_artwork,
                                   safe_relative, store_upload, write_artwork)

# Systems whose emulator/loader paths have been audited for protected play.
# Developer system id -> RoomPage system. Every uploadable system maps to the room of the same name.
PLAYABLE_ROOM_SYSTEMS = {key: key for key in CORES}
STARTUP_SECONDS = 150            # time allowed to download, decrypt and load before the demo clock starts
MAX_SESSION_SECONDS = 12 * 3600  # ceiling for unlimited/preview sessions
MAX_CONTENT_FETCHES = 2          # one retry for a dropped connection
MAX_ABANDONED_PER_HOUR = 5       # sessions that never reached "loaded"
MAX_ARTWORK_READ = 3 * 1024 * 1024
ALLOWANCE_USED = {'code': 'demo_allowance_used', 'message': 'Your demo time for this game has been used.'}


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


def public_open():
    """True once the showcase is open to ordinary players (not just admins)."""
    return enabled() and not admin_only()


def public_gate(user=Depends(optional_user)):
    # Player-facing listings. Developers and their tools are separate from the public rollout.
    if not public_open() and not (user and is_admin_user(user)):
        raise HTTPException(404, 'Developer Showcase is disabled')
    return user


# Developer tools (portal, uploads, deletion, previews of one's own games) need the Developer role or
# admin, checked per endpoint by require_developer / is_admin_user. Only the player-facing endpoints
# (public listing, playing someone else's approved demo) wait for the public rollout.
router = APIRouter(prefix='/auth/developers', tags=['developer-showcase'])


class GameMetadata(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default='', max_length=4000)
    purchase_url: str = Field(default='', max_length=2048)
    demo_seconds: int | None = Field(default=300, ge=10, le=86400)
    published: bool = False
    # Declared by the developer: none / assisted (AI helped write code) / assets (AI art, music or text) / created (mostly made by AI).
    ai_use: Literal['none', 'assisted', 'assets', 'created'] | None = None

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


def serialize(game, db=None):
    # Deliberately no asset key/hash, entrypoint or internal paths.
    result = {key: getattr(game, key) for key in (
        'id', 'title', 'system', 'description', 'purchase_url', 'demo_seconds', 'published', 'approved', 'ai_use')}
    result['room_system'] = PLAYABLE_ROOM_SYSTEMS.get(game.system)
    result['developer'] = None
    result['artwork_url'] = None
    if db is not None:
        owner = db.get(User, game.owner_id)
        result['developer'] = owner.username if owner else None
        if artwork_file(asset_root(), game.asset_key):
            result['artwork_url'] = f'/auth/developers/games/{game.id}/artwork'
    return result


def with_play_counts(items, db):
    """Adds how often each game was really played. Only for developers and admins, never the public list.
    A play is a demo session whose emulator loaded; the owner's own previews and tests do not count."""
    ids = [item['id'] for item in items]
    counts = {}
    if ids:
        rows = (db.query(DeveloperSession.game_id, func.count(DeveloperSession.id),
                         func.count(func.distinct(DeveloperSession.user_id)))
                .join(DeveloperGame, DeveloperGame.id == DeveloperSession.game_id)
                .filter(DeveloperSession.game_id.in_(ids), DeveloperSession.started_at.isnot(None),
                        DeveloperSession.preview.is_(False), DeveloperSession.user_id != DeveloperGame.owner_id)
                .group_by(DeveloperSession.game_id).all())
        counts = {game_id: (plays, players) for game_id, plays, players in rows}
    for item in items:
        item['play_count'], item['player_count'] = counts.get(item['id'], (0, 0))
    return items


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
def public_games(user=Depends(public_gate), db=Depends(get_db)):
    viewer = user  # None when anonymous
    current = now()
    games = []
    for game in db.query(DeveloperGame).filter_by(published=True, approved=True).all():
        item = serialize(game, db)
        if viewer is not None:
            remaining = remaining_for(game, viewer.id, db, current, False)
            item['demo_remaining_seconds'] = remaining      # None = unlimited
            item['demo_used'] = remaining is not None and remaining <= 0
        games.append(item)
    return {'games': games}


@router.get('/portal')
def portal(user=Depends(require_developer), db=Depends(get_db)):
    return {'games': with_play_counts([serialize(g, db) for g in db.query(DeveloperGame).filter_by(owner_id=user.id).all()], db)}


@router.post('/games')
def upload_game(metadata: str = Form(..., max_length=10000), system: str = Form(...),
                entrypoint: str = Form('', max_length=512), rights_confirmed: bool = Form(False),
                file: UploadFile = File(...), artwork: UploadFile | None = File(None),
                user=Depends(require_developer), db=Depends(get_db)):
    if system not in CORES or not (rights_confirmed or is_admin_user(user)):
        raise HTTPException(422, 'Select a supported system and confirm upload rights')
    try:
        body = GameMetadata.model_validate_json(metadata)
        body.title = clean_title(body.title)[:120]
        if body.ai_use is None:
            raise ValueError('AI use must be declared')
        if entrypoint:
            safe_relative(entrypoint)
    except ValueError:
        raise HTTPException(422, 'Invalid game metadata') from None
    file.file.seek(0, 2)
    length = file.file.tell()
    file.file.seek(0)
    if length > MAX_UPLOAD:
        raise HTTPException(413, 'Upload exceeds 128 MiB')
    cover = None
    if artwork is not None and artwork.filename:
        try:
            cover = prepare_artwork(artwork.file.read(MAX_ARTWORK_READ))
        except ValueError as error:
            raise HTTPException(422, str(error)[:200]) from None
    try:
        asset = store_upload(file.file, file.filename or 'game.zip', asset_root(), entrypoint, CORES[system][2],
                             nested_zip=system == 'arcade' and not entrypoint)
    except zipfile.BadZipFile:
        raise HTTPException(422, 'That is not a valid ZIP archive') from None
    except crypto.EncryptionNotConfigured:
        raise HTTPException(503, 'Developer game encryption is not configured') from None
    except ValueError as error:
        raise HTTPException(422, str(error)[:200]) from None
    except OSError:
        raise HTTPException(503, 'Private game storage is unavailable') from None
    if cover:
        try:
            write_artwork(asset_root(), asset['key'], cover)
        except OSError:
            delete_asset(asset_root(), asset['key'])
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
    return serialize(game, db)


@router.put('/games/{game_id}')
def edit_game(game_id: str, body: GameMetadata, user=Depends(require_developer), db=Depends(get_db)):
    game = owned_game(game_id, user, db)
    for key, value in body.model_dump().items():
        if key == 'ai_use' and value is None:
            continue  # an edit that does not mention it keeps the existing declaration
        setattr(game, key, value)
    game.approved = False  # Publication and commercial links require re-review.
    db.commit()
    return serialize(game, db)


@router.get('/admin/games')
def review_games(user=Depends(get_current_user), db=Depends(get_db)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    return {'games': with_play_counts([serialize(g, db) for g in db.query(DeveloperGame).all()], db)}


@router.get('/admin/pending')
def pending_reviews(user=Depends(get_current_user), db=Depends(get_db)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    return {'count': db.query(DeveloperGame).filter_by(approved=False).count()}


@router.post('/games/{game_id}/approve')
def approve_game(game_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    game = owned_game(game_id, user, db)
    game.approved = True
    db.commit()
    return serialize(game, db)


@router.get('/games/{game_id}/artwork')
def game_artwork(game_id: str, user=Depends(optional_user), db=Depends(get_db)):
    game = db.get(DeveloperGame, game_id)
    visible = game and ((public_open() and game.published and game.approved)
                        or (user and (is_admin_user(user) or game.owner_id == user.id)))
    path = artwork_file(asset_root(), game.asset_key) if visible else None
    if not path:
        raise HTTPException(404, 'Artwork not found')
    return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=300'})


@router.delete('/games/{game_id}')
def delete_game(game_id: str, user=Depends(require_developer), db=Depends(get_db)):
    """Owner or admin only. Removes the listing, its sessions, ciphertext, wrapped key and artwork."""
    game = owned_game(game_id, user, db)
    key, title = game.asset_key, game.title
    db.query(DeveloperSession).filter(DeveloperSession.game_id == game.id).delete(synchronize_session=False)
    db.delete(game)
    db.commit()
    try:
        delete_asset(asset_root(), key)  # this game's own files only
    except OSError:
        pass  # the listing is gone; orphaned files are harmless ciphertext
    return {'deleted': True, 'id': game_id, 'title': title}


class AllowanceReset(BaseModel):
    username: str | None = Field(default=None, max_length=64)


@router.post('/games/{game_id}/reset-allowance')
def reset_allowance(game_id: str, body: AllowanceReset, user=Depends(get_current_user), db=Depends(get_db)):
    """Admin testing aid: clears ONE player's demo history for ONE game (default: the admin)."""
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    game = db.get(DeveloperGame, game_id)
    if not game:
        raise HTTPException(404, 'Game not found')
    target = user
    if body.username:
        target = db.query(User).filter(User.username == body.username.strip()).first()
        if not target:
            raise HTTPException(404, 'Player not found')
    cleared = db.query(DeveloperSession).filter(
        DeveloperSession.game_id == game.id, DeveloperSession.user_id == target.id).delete(synchronize_session=False)
    db.commit()
    return {'reset': True, 'username': target.username, 'game': game.title, 'sessions_cleared': cleared}


# ---------------------------------------------------------------- protected play

def now():
    return datetime.now(timezone.utc)


def aware(value):
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


class SessionRequest(BaseModel):
    client_key: str = Field(min_length=80, max_length=120)  # base64 X9.62 uncompressed P-256 point
    # Owners/admins preview without a time limit unless they ask to test the timed demo.
    mode: str = Field(default='preview', pattern='^(preview|demo)$')


def owned_session(session_id, user, db):
    session = db.get(DeveloperSession, session_id)
    # Admins do not get other people's sessions: keys and content are per-session.
    if not session or session.user_id != user.id:
        raise HTTPException(404, 'Session not found')
    return resolve(session, db)


def resolve(session, db):
    """Lazily apply startup timeout and expiry so the database is the source of truth."""
    current = now()
    if session.status == 'starting' and current > aware(session.created_at) + timedelta(seconds=STARTUP_SECONDS):
        session.status = 'failed'
        session.ended_at = current
        db.commit()
    elif session.status == 'active' and session.expires_at and current >= aware(session.expires_at):
        session.status = 'expired'
        session.ended_at = session.expires_at
        db.commit()
    return session


def used_seconds(db, user_id, game_id, current):
    """Demo time this user has already consumed on this game, across all sessions."""
    total = 0.0
    for item in db.query(DeveloperSession).filter(
            DeveloperSession.user_id == user_id, DeveloperSession.game_id == game_id,
            DeveloperSession.started_at.isnot(None), DeveloperSession.preview.is_(False)):
        end = min(value for value in (aware(item.ended_at), aware(item.expires_at), current) if value is not None)
        total += max(0.0, (end - aware(item.started_at)).total_seconds())
    return total


def remaining_for(game, user_id, db, current, preview):
    if preview or game.demo_seconds is None:
        return None
    return max(0, int(game.demo_seconds - used_seconds(db, user_id, game.id, current)))


def session_view(session, game):
    remaining = None
    if session.status == 'active' and session.expires_at and not session.preview and game.demo_seconds is not None:
        remaining = max(0, int((aware(session.expires_at) - now()).total_seconds()))
    return {'id': session.id, 'status': session.status, 'preview': session.preview, 'remaining_seconds': remaining}


@router.post('/games/{game_id}/sessions')
def start_session(game_id: str, body: SessionRequest, user=Depends(get_current_user), db=Depends(get_db)):
    game = db.get(DeveloperGame, game_id)
    admin = is_admin_user(user)
    owner = bool(game and game.owner_id == user.id and developer(user, db))
    if not game or not ((public_open() and game.published and game.approved) or admin or owner):
        raise HTTPException(404, 'Game not found')
    if game.system not in PLAYABLE_ROOM_SYSTEMS:
        raise HTTPException(403, 'Playback is not enabled for this system yet')
    try:
        crypto.master_key()
        blob, meta = encrypted_asset(asset_root(), game.asset_key)
        content_key = crypto.unwrap_content_key(meta, game.asset_key)
    except crypto.EncryptionNotConfigured:
        raise HTTPException(503, 'Developer game encryption is not configured') from None
    except (ValueError, OSError):
        raise HTTPException(409, 'This game must be re-uploaded before it can be played') from None
    try:
        client_public = base64.b64decode(body.client_key, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, 'Invalid browser key') from None
    current = now()
    session_id = uuid.uuid4().hex
    try:
        server_public, wrapped = crypto.wrap_for_client(content_key, client_public, session_id)
    except ValueError:
        raise HTTPException(422, 'Invalid browser key') from None
    preview = (admin or owner) and body.mode == 'preview'
    remaining = remaining_for(game, user.id, db, current, preview)
    if remaining is not None and remaining <= 0:
        raise HTTPException(403, ALLOWANCE_USED)
    abandoned = db.query(DeveloperSession).filter(
        DeveloperSession.user_id == user.id, DeveloperSession.started_at.is_(None),
        DeveloperSession.created_at > current - timedelta(hours=1)).count()
    if abandoned >= MAX_ABANDONED_PER_HOUR:
        raise HTTPException(429, 'Too many demo starts. Try again later.')
    # One live session per user and game. Ending the old one stops its clock.
    for old in db.query(DeveloperSession).filter(
            DeveloperSession.user_id == user.id, DeveloperSession.game_id == game.id,
            DeveloperSession.status.in_(('starting', 'active'))):
        old.status, old.ended_at = 'ended', current
    db.add(DeveloperSession(id=session_id, game_id=game.id, user_id=user.id, status='starting',
                            created_at=current, preview=preview, fetches=0))
    db.commit()
    return {'session_id': session_id, 'server_key': base64.b64encode(server_public).decode(),
            'wrapped_key': base64.b64encode(wrapped).decode(), 'file_name': meta.get('file_name', 'game.zip'),
            'size': meta.get('size'), 'startup_seconds': STARTUP_SECONDS, 'preview': preview,
            'allowance_seconds': remaining, 'game': {**serialize(game, db), 'title': clean_title(game.title)}}


@router.get('/sessions/{session_id}/content')
def session_content(session_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    """Ciphertext only. Useless without the per-session wrapped key."""
    session = owned_session(session_id, user, db)
    if session.status not in ('starting', 'active'):
        raise HTTPException(410, 'This demo session has ended')
    if session.fetches >= MAX_CONTENT_FETCHES:
        raise HTTPException(429, 'This session has already downloaded the game')
    game = db.get(DeveloperGame, session.game_id)
    try:
        blob, _meta = encrypted_asset(asset_root(), game.asset_key)
    except (ValueError, OSError):
        raise HTTPException(404, 'Game package unavailable') from None
    session.fetches += 1
    db.commit()
    return FileResponse(blob, media_type='application/octet-stream',
                        headers={'Cache-Control': 'no-store', 'Pragma': 'no-cache'})


@router.post('/sessions/{session_id}/started')
def session_started(session_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    """The browser reports the emulator loaded the game; only now does the demo clock run."""
    session = owned_session(session_id, user, db)
    game = db.get(DeveloperGame, session.game_id)
    if session.status == 'starting':
        current = now()
        remaining = remaining_for(game, user.id, db, current, session.preview)
        if remaining is not None and remaining <= 0:
            session.status, session.ended_at = 'ended', current
            db.commit()
            raise HTTPException(403, ALLOWANCE_USED)
        session.status, session.started_at = 'active', current
        session.expires_at = current + timedelta(seconds=min(remaining or MAX_SESSION_SECONDS, MAX_SESSION_SECONDS))
        db.commit()
    elif session.status != 'active':
        raise HTTPException(410, 'This demo session has ended')
    return session_view(session, game)


@router.get('/sessions/{session_id}')
def session_status(session_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    session = owned_session(session_id, user, db)
    return session_view(session, db.get(DeveloperGame, session.game_id))


@router.delete('/sessions/{session_id}')
def end_session(session_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    session = owned_session(session_id, user, db)
    if session.status in ('starting', 'active'):
        session.status, session.ended_at = 'ended', now()
        db.commit()
    return session_view(session, db.get(DeveloperGame, session.game_id))
