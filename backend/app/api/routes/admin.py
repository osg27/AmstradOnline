from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.routes.auth import is_admin_user, is_super_admin_user
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.feedback import FeedbackComment, FeedbackItem, FeedbackNotification
from app.models.friendship import DirectMessage, Friendship, LobbyMessage, RoomInvite
from app.models.room import Room, RoomActivity, RoomAccess
from app.models.user import AccountToken, User, UserEntitlement
from app.models.game_source import SavedGameSource
from app.models.play_session import PlaySession
from app.models.amiga_leaderboard import AmigaHighScore
from app.models.auto_score import AutoHighScore, AutoScoreSetting
from app.models.mame_leaderboard import MameHighScore
from app.models.score import Score
from app.models.tournament import Tournament, TournamentEntry, TournamentNotification, TournamentScore
from app.core.play_history import serialize_session
from app.core.entitlements import PLAN_ENTITLEMENTS, SUPPORTER_ENTITLEMENTS, entitlements_for

router = APIRouter(prefix="/auth/admin", tags=["admin"])
VALID_ROLES = {"user", "tester", "admin"}


class UserRoleRequest(BaseModel):
    role: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, value):
        normalized = value.lower().strip()
        if normalized not in VALID_ROLES:
            raise ValueError("Unsupported role")
        return normalized


class UserPlanRequest(BaseModel):
    plan: str

    @field_validator("plan")
    @classmethod
    def validate_plan(cls, value):
        normalized = value.upper().strip()
        if normalized not in PLAN_ENTITLEMENTS:
            raise ValueError("Unsupported plan")
        return normalized


class UserGrantRequest(BaseModel):
    entitlement: str

    @field_validator("entitlement")
    @classmethod
    def validate_entitlement(cls, value):
        if value not in SUPPORTER_ENTITLEMENTS:
            raise ValueError("Unsupported entitlement")
        return value


def get_current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")

    token = authorization.split(" ", 1)[1]
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(status_code=401, detail="Invalid token")

    user = db.query(User).filter(User.id == int(payload["sub"])).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not is_admin_user(user):
        raise HTTPException(status_code=403, detail="Admin access required")

    return user


@router.get('/play-history')
def get_play_history(
    db: Session = Depends(get_db), admin_user: User = Depends(require_admin),
    offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100),
    search: str = Query(default='', max_length=120), system: str = Query(default='', max_length=32),
    mode: str = Query(default='', pattern='^(solo|multiplayer)?$'),
    connected: bool | None = None, since: datetime | None = None, until: datetime | None = None,
    room_code: str = Query(default='', max_length=16),
):
    query = db.query(PlaySession)
    if room_code:
        query = query.filter(PlaySession.room_code == room_code.upper())
    if search.strip():
        pattern = '%' + search.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        query = query.filter(PlaySession.username.ilike(pattern, escape='\\') | PlaySession.host_name.ilike(pattern, escape='\\') | PlaySession.game.ilike(pattern, escape='\\') | PlaySession.room_code.ilike(pattern, escape='\\'))
    if system:
        query = query.filter(PlaySession.system == system)
    if mode:
        query = query.filter(PlaySession.mode == mode)
    if connected is not None:
        query = query.filter(PlaySession.ever_connected == connected)
    if since:
        query = query.filter(PlaySession.started_at >= since)
    if until:
        query = query.filter(PlaySession.started_at <= until)
    now = datetime.now(timezone.utc)
    hosts = query.filter(PlaySession.is_host.is_(True))
    games = hosts.filter(PlaySession.game.isnot(None))
    daily = games.with_entities(func.date(PlaySession.started_at).label('day'), func.sum(PlaySession.duration_seconds).label('seconds')).group_by(func.date(PlaySession.started_at)).order_by(func.date(PlaySession.started_at).desc()).limit(31).all()
    systems = games.with_entities(PlaySession.system, func.sum(PlaySession.duration_seconds).label('seconds')).group_by(PlaySession.system).order_by(func.sum(PlaySession.duration_seconds).desc()).limit(10).all()
    return {
        'total': query.count(),
        'summary': {'rooms': hosts.with_entities(PlaySession.room_id).distinct().count(),
                    'players': query.with_entities(PlaySession.user_id).distinct().count(),
                    'game_seconds': games.with_entities(func.coalesce(func.sum(PlaySession.duration_seconds), 0)).scalar(),
                    'connected_rooms': hosts.filter(PlaySession.ever_connected.is_(True)).with_entities(PlaySession.room_id).distinct().count()},
        'daily': [{'day': str(row.day), 'seconds': row.seconds or 0} for row in reversed(daily)],
        'systems': [{'system': row.system, 'seconds': row.seconds or 0} for row in systems],
        'sessions': [serialize_session(row, now) for row in query.order_by(PlaySession.started_at.desc(), PlaySession.id.desc()).offset(offset).limit(limit)],
    }


@router.get("/stats")
def get_admin_stats(
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_admin),
):
    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(days=1)
    week_ago = now - timedelta(days=7)

    total_users = db.query(func.count(User.id)).scalar() or 0
    total_rooms = db.query(func.count(Room.id)).scalar() or 0
    total_logins = db.query(func.coalesce(func.sum(User.login_count), 0)).scalar() or 0
    active_today = db.query(func.count(User.id)).filter(User.last_login_at >= day_ago).scalar() or 0
    active_week = db.query(func.count(User.id)).filter(User.last_login_at >= week_ago).scalar() or 0

    recent_users = (
        db.query(User)
        .order_by(User.last_login_at.desc(), User.created_at.desc())
        .limit(100)
        .all()
    )
    granted_tournament_ids = {
        user_id for (user_id,) in db.query(UserEntitlement.user_id).filter(
            UserEntitlement.entitlement == "create_tournaments",
        ).all()
    }
    from app.models.developer_game import DeveloperProfile
    developer_ids = {
        user_id for (user_id,) in db.query(DeveloperProfile.user_id).filter(DeveloperProfile.enabled.is_(True)).all()
    }
    active_rooms = []
    if is_super_admin_user(admin_user):
        active_cutoff = now - timedelta(seconds=60)
        activity_rows = (
            db.query(RoomActivity, Room, User)
            .join(Room, Room.id == RoomActivity.room_id)
            .join(User, User.id == RoomActivity.user_id)
            .filter(RoomActivity.last_seen_at >= active_cutoff)
            .order_by(Room.created_at.desc(), RoomActivity.last_seen_at.desc())
            .all()
        )
        room_activity = {}
        for activity, room, user in activity_rows:
            entry = room_activity.setdefault(room.id, {
                "room_code": room.room_code,
                "system": room.system or "cpc",
                "game_name": room.current_game,
                "created_at": room.created_at,
                "players": [],
            })
            entry["players"].append({
                "username": user.username,
                "role": "Host" if user.id == room.owner_user_id else "Guest",
                "last_seen_at": activity.last_seen_at,
            })
        active_rooms = list(room_activity.values())

    return {
        "admin": admin_user.username,
        "is_super_admin": is_super_admin_user(admin_user),
        "totals": {
            "users": total_users,
            "rooms": total_rooms,
            "logins": int(total_logins),
            "active_today": active_today,
            "active_week": active_week,
        },
        "recent_users": [
            {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "created_at": user.created_at,
                "last_login_at": user.last_login_at,
                "login_count": user.login_count or 0,
                "role": user.role,
                "plan": user.plan or "FREE",
                "is_super_admin": is_super_admin_user(user),
                "can_create_tournaments": "create_tournaments" in entitlements_for(user, db),
                "tournament_granted": user.id in granted_tournament_ids,
                "developer": user.id in developer_ids,
            }
            for user in recent_users
        ],
        "active_rooms": active_rooms,
    }


@router.patch("/users/{user_id}/role")
def update_user_role(
    user_id: int,
    payload: UserRoleRequest,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if is_super_admin_user(user):
        raise HTTPException(status_code=403, detail="The super admin role is protected")
    if user.id == admin_user.id:
        raise HTTPException(status_code=400, detail="You cannot change your own admin role")

    user.role = payload.role
    db.commit()
    return {"id": user.id, "username": user.username, "role": user.role}


@router.patch("/users/{user_id}/plan")
def update_user_plan(user_id: int, payload: UserPlanRequest, db: Session = Depends(get_db),
                     admin_user: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.plan = payload.plan
    db.commit()
    return {"id": user.id, "plan": user.plan, "entitlements": sorted(entitlements_for(user, db))}


@router.post("/users/{user_id}/entitlements")
def grant_user_entitlement(user_id: int, payload: UserGrantRequest, db: Session = Depends(get_db),
                           admin_user: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not db.query(UserEntitlement).filter(UserEntitlement.user_id == user_id,
                                           UserEntitlement.entitlement == payload.entitlement).first():
        db.add(UserEntitlement(user_id=user_id, entitlement=payload.entitlement))
        db.commit()
    return {"id": user.id, "entitlements": sorted(entitlements_for(user, db))}


@router.delete("/users/{user_id}/entitlements/{entitlement}")
def revoke_user_entitlement(user_id: int, entitlement: str, db: Session = Depends(get_db),
                            admin_user: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    db.query(UserEntitlement).filter(UserEntitlement.user_id == user_id,
                                     UserEntitlement.entitlement == entitlement).delete(synchronize_session=False)
    db.commit()
    return {"id": user.id, "entitlements": sorted(entitlements_for(user, db))}


@router.delete("/users/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin_user: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if is_super_admin_user(user):
        raise HTTPException(status_code=403, detail="The super admin account is protected")
    if user.id == admin_user.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own admin account")

    feedback_ids = [
        feedback_id
        for (feedback_id,) in db.query(FeedbackItem.id).filter(FeedbackItem.user_id == user.id).all()
    ]
    if feedback_ids:
        db.query(FeedbackComment).filter(FeedbackComment.feedback_id.in_(feedback_ids)).delete(
            synchronize_session=False
        )
        db.query(FeedbackNotification).filter(FeedbackNotification.feedback_id.in_(feedback_ids)).delete(
            synchronize_session=False
        )
        db.query(FeedbackItem).filter(FeedbackItem.id.in_(feedback_ids)).delete(synchronize_session=False)

    db.query(FeedbackComment).filter(FeedbackComment.user_id == user.id).delete(synchronize_session=False)
    db.query(FeedbackNotification).filter(FeedbackNotification.user_id == user.id).delete(synchronize_session=False)
    db.query(Friendship).filter(
        (Friendship.requester_id == user.id) | (Friendship.addressee_id == user.id)
    ).delete(synchronize_session=False)
    owned_room_ids = db.query(Room.id).filter(Room.owner_user_id == user.id)
    db.query(RoomInvite).filter(
        (RoomInvite.sender_id == user.id)
        | (RoomInvite.recipient_id == user.id)
        | RoomInvite.room_id.in_(owned_room_ids)
    ).delete(synchronize_session=False)
    db.query(RoomActivity).filter(
        (RoomActivity.user_id == user.id) | RoomActivity.room_id.in_(owned_room_ids)
    ).delete(synchronize_session=False)
    db.query(RoomAccess).filter(
        (RoomAccess.user_id == user.id) | RoomAccess.room_id.in_(owned_room_ids)
    ).delete(synchronize_session=False)
    db.query(LobbyMessage).filter(LobbyMessage.sender_id == user.id).delete(synchronize_session=False)
    db.query(DirectMessage).filter(
        (DirectMessage.sender_id == user.id) | (DirectMessage.recipient_id == user.id)
    ).delete(synchronize_session=False)
    db.query(Room).filter(Room.owner_user_id == user.id).delete(synchronize_session=False)
    db.query(AccountToken).filter(AccountToken.user_id == user.id).delete(synchronize_session=False)
    db.query(UserEntitlement).filter(UserEntitlement.user_id == user.id).delete(synchronize_session=False)
    db.query(SavedGameSource).filter(SavedGameSource.user_id == user.id).delete(synchronize_session=False)
    db.query(PlaySession).filter((PlaySession.user_id == user.id) | (PlaySession.host_id == user.id)).delete(synchronize_session=False)

    # Score, leaderboard and tournament rows also reference the user; without removing them
    # the final delete fails on a foreign key for anyone who has played or competed.
    for model in (Score, AmigaHighScore, AutoHighScore, MameHighScore):
        db.query(model).filter(model.user_id == user.id).delete(synchronize_session=False)
    db.query(AutoScoreSetting).filter(AutoScoreSetting.updated_by == user.id).update(
        {AutoScoreSetting.updated_by: None}, synchronize_session=False,
    )
    owned_tournaments = db.query(Tournament).filter(Tournament.creator_user_id == user.id).all()
    owned_tournament_ids = [item.id for item in owned_tournaments]
    tournament_rom_paths = []
    if owned_tournaments:
        from app.api.routes.tournaments import tournament_rom_path
        tournament_rom_paths = [tournament_rom_path(item) for item in owned_tournaments]
    notification_filter = (
        (TournamentNotification.recipient_user_id == user.id) | (TournamentNotification.actor_user_id == user.id)
    )
    score_filter = TournamentScore.user_id == user.id
    entry_filter = TournamentEntry.user_id == user.id
    if owned_tournament_ids:
        notification_filter = notification_filter | TournamentNotification.tournament_id.in_(owned_tournament_ids)
        score_filter = score_filter | TournamentScore.tournament_id.in_(owned_tournament_ids)
        entry_filter = entry_filter | TournamentEntry.tournament_id.in_(owned_tournament_ids)
    db.query(TournamentNotification).filter(notification_filter).delete(synchronize_session=False)
    db.query(TournamentScore).filter(score_filter).delete(synchronize_session=False)
    db.query(TournamentEntry).filter(entry_filter).delete(synchronize_session=False)
    if owned_tournament_ids:
        db.query(Tournament).filter(Tournament.id.in_(owned_tournament_ids)).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    for path in tournament_rom_paths:
        path.unlink(missing_ok=True)
