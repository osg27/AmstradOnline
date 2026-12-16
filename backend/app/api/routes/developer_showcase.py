"""Metadata and authenticated signaling only. There is no asset GET endpoint."""
import json
import re
import uuid
from urllib.parse import quote, urlsplit
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from app.api.routes.admin import get_current_user
from app.api.routes.auth import is_admin_user
from app.core.database import get_db
from app.models.user import User
from app.models.developer_game import DeveloperGame, DeveloperProfile, DeveloperSession
from app.protected.registry import CORES
from app.protected.storage import MAX_UPLOAD, safe_relative
from app.services import protected_worker as worker


def optional_user(authorization: str | None = Header(default=None), db=Depends(get_db)):
    if not authorization:
        return None
    try:
        return get_current_user(authorization, db)
    except HTTPException:
        return None


def feature(user=Depends(optional_user)):
    # Public rollout is independent from authenticated administrator testing.
    if (worker.admin_only() or not worker.enabled()) and not (user and is_admin_user(user)):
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


class SessionRequest(BaseModel):
    game_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    # Administrators preview without a time limit unless they ask for the demo.
    mode: str = Field(default='preview', pattern='^(preview|demo)$')


class Offer(BaseModel):
    type: str = Field(pattern='^offer$')
    sdp: str = Field(min_length=1, max_length=65536)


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


def owned_session(session_id, user, db):
    session = db.get(DeveloperSession, session_id)
    # Admin monitoring does not grant access to another user's controls/media.
    if not session or session.user_id != user.id:
        raise HTTPException(404, 'Session not found')
    return session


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


@router.get('/cores')
def cores():
    try:
        states = {item['system']: item for item in worker.call('GET', '/cores')['cores']}
    except HTTPException:
        states = {}
    return {'cores': [{'system': key, 'name': value[0], 'extensions': value[2],
                       'available': states.get(key, {}).get('available') is True,
                       'reason': states.get(key, {}).get('reason', '')}
                      for key, value in CORES.items()]}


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
    asset = worker.call('POST', '/assets', raw=file.file, headers={
        'Content-Length': str(length),
        'X-Game-System': system, 'X-Game-Entrypoint': quote(entrypoint, safe=''),
        'X-Game-Filename': quote((file.filename or 'game.zip').replace('\\', '/').split('/')[-1], safe=''),
    })
    game = DeveloperGame(id=uuid.uuid4().hex, owner_id=user.id, system=system,
                         asset_key=asset['key'], asset_hash=asset['sha256'], entrypoint=asset.get('entrypoint', entrypoint),
                         **body.model_dump())
    db.add(game)
    try:
        db.commit()
    except Exception:
        db.rollback()
        worker.call('DELETE', '/assets/' + asset['key'])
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


@router.post('/sessions')
def start_session(body: SessionRequest, user=Depends(get_current_user), db=Depends(get_db)):
    game = db.get(DeveloperGame, body.game_id)
    if not game or not ((game.published and game.approved) or is_admin_user(user)
                        or (game.owner_id == user.id and developer(user, db))):
        raise HTTPException(404, 'Game not found')
    admin = is_admin_user(user)
    preview = admin and body.mode == 'preview'
    session = DeveloperSession(id=uuid.uuid4().hex, game_id=game.id, user_id=user.id)
    db.add(session)
    db.commit()
    try:
        state = worker.call('POST', '/sessions', {
            'id': session.id, 'system': game.system, 'asset_key': game.asset_key,
            'asset_hash': game.asset_hash, 'demo_seconds': None if preview else game.demo_seconds,
            'admin_test': admin, 'preview': preview,
        })
    except HTTPException:
        session.status = 'failed'
        db.commit()
        raise
    session.status = state['status']
    db.commit()
    return {'id': session.id, 'status': session.status, 'game': serialize(game), 'preview': preview}


@router.get('/sessions/{session_id}')
def session_status(session_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    session = owned_session(session_id, user, db)
    state = worker.call('GET', '/sessions/' + session.id)
    session.status = state['status']
    db.commit()
    result = {**{key: state.get(key) for key in ('id', 'status', 'expires_at', 'remaining_seconds',
                                                  'reason', 'preview', 'disks')},
              'game': {**serialize(db.get(DeveloperGame, session.game_id)),
                       'title': clean_title(db.get(DeveloperGame, session.game_id).title)}}
    if is_admin_user(user):
        result['diagnostics'] = state.get('diagnostics', {})  # administrators only
    return result


@router.post('/sessions/{session_id}/offer')
def session_offer(session_id: str, body: Offer, user=Depends(get_current_user), db=Depends(get_db)):
    session = owned_session(session_id, user, db)
    answer = worker.call('POST', '/sessions/' + session.id + '/offer', body.model_dump())
    return {'type': answer['type'], 'sdp': answer['sdp']}


@router.delete('/sessions/{session_id}')
def stop_session(session_id: str, user=Depends(get_current_user), db=Depends(get_db)):
    session = owned_session(session_id, user, db)
    state = worker.call('DELETE', '/sessions/' + session.id)
    session.status = state['status']
    db.commit()
    return state


@router.get('/admin/sessions')
def monitoring(user=Depends(get_current_user)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    return worker.call('GET', '/sessions')


@router.get('/admin/health')
def testing_health(user=Depends(get_current_user)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    try:
        states = worker.call('GET', '/cores')['cores']
        return {'reachable': True, 'ready_systems': sum(c.get('available') is True for c in states),
                'public_enabled': worker.enabled(), 'message': 'Streaming worker connected'}
    except HTTPException as error:
        return {'reachable': False, 'ready_systems': 0, 'public_enabled': worker.enabled(),
                'message': str(error.detail)}


@router.delete('/admin/sessions/{session_id}')
def terminate_session(session_id: str, user=Depends(get_current_user)):
    if not is_admin_user(user):
        raise HTTPException(403, 'Admin access required')
    if not __import__('re').fullmatch(r'[a-f0-9]{32}', session_id):
        raise HTTPException(404, 'Session not found')
    return worker.call('DELETE', '/sessions/' + session_id)
