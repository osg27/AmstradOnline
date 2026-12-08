"""Multi-game tournament series (2-5 games) with cumulative placement-point standings.

Every round of a series is an ordinary ``Tournament`` row, so ROM handling, play and score
recording reuse the single-game tournament code. This module only adds the container,
membership and the cumulative table. It must be included before the tournaments router so
``/tournaments/series/...`` is not captured by ``/tournaments/{code}``.
"""
import random
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routes.auth import get_current_user, is_admin_user, require_verified_user
from app.api.routes.tournaments import (
    CODE_CHARS,
    MAX_SERIES_ROUNDS,
    aware,
    delete_tournament_rows,
    serialize_tournament,
    tournament_rom_path,
    tournament_status,
    utc_now,
)
from app.core.database import get_db
from app.core.entitlements import require_entitlement
from app.models.tournament import (
    Tournament, TournamentEntry, TournamentScore, TournamentSeries, TournamentSeriesEntry,
)
from app.models.user import User

router = APIRouter(prefix="/tournaments/series", tags=["tournament-series"])

MIN_SERIES_ROUNDS = 2
# Placement points per finishing position; everyone with a score below the table still earns 1.
PLACEMENT_POINTS = (10, 8, 6, 5, 4, 3, 2, 1)


class SeriesCreate(BaseModel):
    name: str = Field(..., min_length=3, max_length=120)
    duration_hours: int = Field(..., ge=1, le=24 * 30)
    is_public: bool = True


def placement_points(rank: int) -> int:
    return PLACEMENT_POINTS[rank - 1] if rank <= len(PLACEMENT_POINTS) else 1


def series_status(series: TournamentSeries) -> str:
    now = utc_now()
    if now < aware(series.starts_at):
        return "upcoming"
    if now >= aware(series.ends_at):
        return "completed"
    return "active"


def get_series(code: str, db: Session) -> TournamentSeries:
    series = db.query(TournamentSeries).filter(TournamentSeries.code == code.upper()).first()
    if not series:
        raise HTTPException(status_code=404, detail="Series not found")
    return series


def series_rounds(series: TournamentSeries, db: Session) -> list[Tournament]:
    return db.query(Tournament).filter(Tournament.series_id == series.id).order_by(
        Tournament.round_order, Tournament.id,
    ).all()


def can_manage_series(series: TournamentSeries, user: User) -> bool:
    return is_admin_user(user) or series.creator_user_id == user.id


def is_member(series: TournamentSeries, user_id: int, db: Session) -> bool:
    return db.query(TournamentSeriesEntry).filter(
        TournamentSeriesEntry.series_id == series.id, TournamentSeriesEntry.user_id == user_id,
    ).first() is not None


def compute_standings(series: TournamentSeries, rounds: list[Tournament], db: Session) -> list[dict]:
    """Cumulative table: placement points per round, summed. Ties on score share a place."""
    members = {
        user_id: username for user_id, username in db.query(User.id, User.username).join(
            TournamentSeriesEntry, TournamentSeriesEntry.user_id == User.id,
        ).filter(TournamentSeriesEntry.series_id == series.id).all()
    }
    table = {
        user_id: {"user_id": user_id, "username": username, "points": 0, "wins": 0, "rounds": {}}
        for user_id, username in members.items()
    }
    for tournament in rounds:
        scores = db.query(TournamentScore).filter(TournamentScore.tournament_id == tournament.id).order_by(
            desc(TournamentScore.score), TournamentScore.achieved_at,
        ).all()
        rank = 0
        previous_score = None
        for position, score in enumerate(scores, start=1):
            if score.score != previous_score:
                rank = position
                previous_score = score.score
            row = table.get(score.user_id)
            if row is None:
                continue
            points = placement_points(rank)
            row["points"] += points
            row["wins"] += 1 if rank == 1 else 0
            row["rounds"][tournament.code] = {"score": score.score, "rank": rank, "points": points}
    ordered = sorted(table.values(), key=lambda row: (-row["points"], -row["wins"], row["username"].casefold()))
    previous_key = None
    place = 0
    for position, row in enumerate(ordered, start=1):
        key = (row["points"], row["wins"])
        if key != previous_key:
            place = position
            previous_key = key
        row["rank"] = place
        row.pop("user_id")
    return ordered


def serialize_series(series: TournamentSeries, db: Session, user: User) -> dict:
    rounds = series_rounds(series, db)
    return {
        "code": series.code,
        "name": series.name,
        "creator_user_id": series.creator_user_id,
        "is_creator": series.creator_user_id == user.id,
        "can_manage": can_manage_series(series, user),
        "is_public": bool(series.is_public),
        "starts_at": series.starts_at,
        "ends_at": series.ends_at,
        "status": series_status(series),
        "joined": is_member(series, user.id, db),
        "member_count": db.query(TournamentSeriesEntry).filter(TournamentSeriesEntry.series_id == series.id).count(),
        "round_count": len(rounds),
        "min_rounds": MIN_SERIES_ROUNDS,
        "max_rounds": MAX_SERIES_ROUNDS,
        "ready": len(rounds) >= MIN_SERIES_ROUNDS,
    }


@router.post("")
def create_series(
    payload: SeriesCreate,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    require_entitlement(user, db, "create_tournaments")
    starts_at = utc_now()
    series = TournamentSeries(
        code="".join(random.choice(CODE_CHARS) for _ in range(8)),
        name=payload.name.strip(),
        creator_user_id=user.id,
        is_public=payload.is_public,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=payload.duration_hours),
    )
    while db.query(TournamentSeries).filter(TournamentSeries.code == series.code).first():
        series.code = "".join(random.choice(CODE_CHARS) for _ in range(8))
    db.add(series)
    db.flush()
    db.add(TournamentSeriesEntry(series_id=series.id, user_id=user.id))
    db.commit()
    db.refresh(series)
    return serialize_series(series, db, user)


@router.get("/mine")
def my_series(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(TournamentSeries).join(
        TournamentSeriesEntry, TournamentSeriesEntry.series_id == TournamentSeries.id,
    ).filter(TournamentSeriesEntry.user_id == user.id).order_by(desc(TournamentSeries.created_at)).limit(50).all()
    return [serialize_series(item, db, user) for item in rows]


@router.get("/public")
def public_series(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(TournamentSeries).filter(
        TournamentSeries.is_public.is_(True),
    ).order_by(desc(TournamentSeries.created_at)).limit(100).all()
    return [serialize_series(item, db, user) for item in rows]


@router.get("/{code}")
def series_details(code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    series = get_series(code, db)
    rounds = series_rounds(series, db)
    return {
        **serialize_series(series, db, user),
        "rounds": [serialize_tournament(item, db, user.id) for item in rounds],
        "standings": compute_standings(series, rounds, db),
    }


@router.post("/{code}/join")
def join_series(code: str, user: User = Depends(require_verified_user), db: Session = Depends(get_db)):
    series = get_series(code, db)
    if series_status(series) == "completed":
        raise HTTPException(status_code=409, detail="This series has finished")
    try:
        if not is_member(series, user.id, db):
            db.add(TournamentSeriesEntry(series_id=series.id, user_id=user.id))
        for tournament in series_rounds(series, db):
            exists = db.query(TournamentEntry).filter(
                TournamentEntry.tournament_id == tournament.id, TournamentEntry.user_id == user.id,
            ).first()
            if not exists:
                db.add(TournamentEntry(tournament_id=tournament.id, user_id=user.id))
        db.commit()
    except IntegrityError:
        db.rollback()
    return serialize_series(series, db, user)


@router.delete("/{code}")
def delete_series(code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    series = get_series(code, db)
    if not can_manage_series(series, user):
        raise HTTPException(status_code=403, detail="Only the creator or an admin can delete a series")
    rounds = series_rounds(series, db)
    rom_paths: list[Path] = [tournament_rom_path(item) for item in rounds]
    for tournament in rounds:
        delete_tournament_rows(db, tournament)
    db.query(TournamentSeriesEntry).filter(TournamentSeriesEntry.series_id == series.id).delete(
        synchronize_session=False,
    )
    db.delete(series)
    db.commit()
    for path in rom_paths:
        path.unlink(missing_ok=True)
    return {"deleted": True, "code": series.code}
