from sqlalchemy import desc
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends, Query, Header, HTTPException

from app.api.routes.auth import require_verified_user
from app.core.security import decode_access_token
from app.highscores.amiga.registry import get_extractor
from app.highscores.auto.registry import get_definition
from app.models.amiga_leaderboard import AmigaHighScore
from app.models.auto_score import AutoHighScore, AutoScoreSetting
from app.models.mame_leaderboard import MameHighScore, MameLeaderboardGame
from app.models.score import Score
from app.models.user import User
from app.schemas.score import LeaderboardEntry, RecentScoreEntry, ScoreResponse, ScoreSubmit
from app.core.database import get_db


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

router = APIRouter(prefix="/scores", tags=["scores"])

CONSOLE_SYSTEM_LABELS = {"nes": "NES", "snes": "SNES", "megadrive": "Mega Drive", "mastersystem": "Master System"}


@router.get("/recent", response_model=list[RecentScoreEntry])
def get_recent_scores(
    limit: int = Query(12, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """Return one platform-aware activity feed for every supported scoreboard."""
    fetch_limit = min(50, limit)
    mame_rows = (
        db.query(MameHighScore, User.username, MameLeaderboardGame.display_name)
        .join(User, MameHighScore.user_id == User.id)
        .join(MameLeaderboardGame, MameHighScore.rom_name == MameLeaderboardGame.rom_name)
        .filter(
            MameLeaderboardGame.leaderboard_supported == True,  # noqa: E712
            MameLeaderboardGame.enabled == True,  # noqa: E712
        )
        .order_by(desc(MameHighScore.created_at), desc(MameHighScore.id))
        .limit(fetch_limit)
        .all()
    )
    amiga_rows = (
        db.query(AmigaHighScore, User.username)
        .join(User, AmigaHighScore.user_id == User.id)
        .order_by(desc(AmigaHighScore.created_at), desc(AmigaHighScore.id))
        .limit(fetch_limit)
        .all()
    )

    console_rows = (
        db.query(AutoHighScore, User.username)
        .join(User, AutoHighScore.user_id == User.id)
        .order_by(desc(AutoHighScore.created_at), desc(AutoHighScore.id))
        .limit(fetch_limit)
        .all()
    )
    disabled_definitions = {
        definition_id for (definition_id,) in db.query(AutoScoreSetting.definition_id).filter(
            AutoScoreSetting.disabled == True,  # noqa: E712
        ).all()
    }

    entries = [
        RecentScoreEntry(
            username=username,
            system="arcade",
            system_name="MAME Arcade",
            game_key=score.rom_name,
            game_name=display_name or score.rom_name,
            score=score.score,
            created_at=score.created_at,
        )
        for score, username, display_name in mame_rows
    ]
    entries.extend(
        RecentScoreEntry(
            username=username,
            system="amiga",
            system_name="Amiga",
            game_key=score.game_key,
            game_name=(get_extractor(score.game_key).title if get_extractor(score.game_key) else score.game_key),
            score=score.score,
            created_at=score.created_at,
        )
        for score, username in amiga_rows
    )
    for score, username in console_rows:
        definition = get_definition(score.definition_id)
        if not definition or score.definition_id in disabled_definitions:
            continue
        entries.append(RecentScoreEntry(
            username=username,
            system=score.system,
            system_name=CONSOLE_SYSTEM_LABELS.get(score.system, score.system.upper()),
            game_key=score.definition_id,
            game_name=definition["title"],
            score=score.score,
            created_at=score.created_at,
        ))
    entries.sort(key=lambda entry: entry.created_at, reverse=True)
    return entries[:limit]


@router.post("/submit", response_model=ScoreResponse)
def submit_score(
    score_data: ScoreSubmit,
    current_user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    """Submit a score for a game."""
    score = Score(
        user_id=current_user.id,
        game=score_data.game,
        system=score_data.system,
        score=score_data.score,
        input_replay=score_data.input_replay,
    )
    db.add(score)
    db.commit()
    db.refresh(score)
    return score


@router.get("/leaderboard/{system}/{game}")
def get_leaderboard(
    system: str,
    game: str,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Get top scores for a game on a system."""
    scores = (
        db.query(Score, User.username)
        .join(User, Score.user_id == User.id)
        .filter(Score.system == system, Score.game == game)
        .order_by(desc(Score.score), Score.created_at)
        .limit(limit)
        .all()
    )

    return [
        LeaderboardEntry(
            rank=index + 1,
            username=username,
            score=score.score,
            created_at=score.created_at,
        )
        for index, (score, username) in enumerate(scores)
    ]


@router.get("/personal/{system}/{game}")
def get_personal_scores(
    system: str,
    game: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get current user's scores for a game on a system."""
    scores = (
        db.query(Score)
        .filter(
            Score.user_id == current_user.id,
            Score.system == system,
            Score.game == game,
        )
        .order_by(desc(Score.score), Score.created_at)
        .all()
    )
    return scores
