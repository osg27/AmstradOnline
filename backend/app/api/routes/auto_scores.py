import logging
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.api.routes.admin import require_admin
from app.api.routes.auth import require_verified_user
from app.core.database import get_db
from app.highscores.auto.registry import (
    SUPPORTED_SYSTEMS, attribution, find_by_sha1, find_by_title, get_definition, list_definitions,
)
from app.api.routes.tournaments import record_console_score
from app.models.auto_score import AutoHighScore, AutoScoreSetting
from app.models.user import User
from app.schemas.auto_score import AutoScoreSettingUpdate, AutoScoreSubmit

router = APIRouter(prefix="/scores/auto", tags=["auto-scores"])
admin_router = APIRouter(prefix="/auth/admin/auto-scores", tags=["auto-scores-admin"])
global_router = APIRouter(prefix="/auth/admin/auto-scores-global", tags=["auto-scores-admin"])
logger = logging.getLogger(__name__)

# A run shorter than this (about ten seconds at 60 fps) is not a real play-through.
MIN_RUN_FRAMES = 600


GLOBAL_SWITCH_ID = "__global__"


def is_disabled(db: Session, definition_id: str) -> bool:
    """True when this definition, or every automatic scoreboard, is switched off.

    Global kill switch: the admin toggle (a row in auto_score_settings) or the
    AUTO_SCORES_ENABLED=false environment variable. Nothing is deleted either way.
    """
    if os.getenv("AUTO_SCORES_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        return True
    rows = db.query(AutoScoreSetting).filter(
        AutoScoreSetting.definition_id.in_([definition_id, GLOBAL_SWITCH_ID])
    ).all()
    return any(row.disabled for row in rows)


def validate_submission(definition: dict, payload: AutoScoreSubmit) -> str | None:
    """Return a rejection reason, or None when the submission is plausible."""
    if payload.rom_sha1.lower() not in definition["sha1"] and not payload.title_match:
        return "ROM does not match this definition"
    if not payload.started_at_zero:
        return "Run was not observed from the start of a game"
    if payload.run_frames < MIN_RUN_FRAMES:
        return "Run was too short"
    if payload.score < 1 or payload.score > definition["max_score"]:
        return "Score is outside the possible range"
    return None


@router.get("/definition")
def resolve_definition(
    system: str = Query(max_length=32),
    sha1: str = Query(min_length=40, max_length=400, description="Comma separated candidate SHA-1 hashes"),
    db: Session = Depends(get_db),
    title: str = Query(default="", max_length=200, description="Game or file name, used when no hash matches"),
):
    if system not in SUPPORTED_SYSTEMS:
        raise HTTPException(status_code=404, detail="Automatic scoreboards are not available for this system")
    candidates = [item.strip().lower() for item in sha1.split(",") if item.strip()]
    definition, matched = find_by_sha1(system, candidates)
    matched_by = "sha1"
    if not definition and isinstance(title, str) and title.strip() and candidates:
        # Another region or revision: try the definition anyway; the run rules decide.
        definition, matched, matched_by = find_by_title(system, title), candidates[0], "title"
    if not definition or is_disabled(db, definition["id"]):
        raise HTTPException(status_code=404, detail="No automatic scoreboard for this game")
    return {"matched_sha1": matched, "matched_by": matched_by, "definition": definition}


@router.get("/leaderboards/{definition_id:path}")
def get_leaderboard(definition_id: str, db: Session = Depends(get_db)):
    definition = get_definition(definition_id)
    if not definition:
        raise HTTPException(status_code=404, detail="Automatic leaderboard not found")
    if is_disabled(db, definition_id):
        return []
    rows = (
        db.query(AutoHighScore, User.username)
        .join(User, AutoHighScore.user_id == User.id)
        .filter(AutoHighScore.definition_id == definition_id)
        .order_by(desc(AutoHighScore.score), AutoHighScore.created_at)
        .limit(10)
        .all()
    )
    return [
        {"rank": index, "username": username, "score": row.score}
        for index, (row, username) in enumerate(rows, start=1)
    ]


@router.post("/submit")
def submit_score(
    payload: AutoScoreSubmit,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    definition = get_definition(payload.definition_id)
    if not definition or is_disabled(db, definition["id"]):
        raise HTTPException(status_code=404, detail="No automatic scoreboard for this game")
    problem = validate_submission(definition, payload)
    if problem:
        logger.info("Rejected auto score definition=%s user=%s: %s", definition["id"], user.id, problem)
        raise HTTPException(status_code=422, detail=problem)

    try:
        record_console_score(db, user, definition["id"], payload.rom_sha1, payload.score, payload.session_id)
    except Exception:
        # A tournament problem must never lose the personal-best score.
        db.rollback()
        logger.exception("Could not record tournament score definition=%s user=%s", definition["id"], user.id)

    existing = db.query(AutoHighScore).filter(
        AutoHighScore.user_id == user.id,
        AutoHighScore.definition_id == definition["id"],
    ).first()
    if existing and existing.score >= payload.score:
        return {"status": "ok", "improved": False, "personal_best": existing.score}
    if existing:
        existing.score = payload.score
        existing.rom_sha1 = payload.rom_sha1.lower()
        existing.session_id = payload.session_id
        existing.run_frames = payload.run_frames
        existing.created_at = datetime.now(timezone.utc)
    else:
        db.add(AutoHighScore(
            user_id=user.id,
            definition_id=definition["id"],
            system=definition["system"],
            score=payload.score,
            rom_sha1=payload.rom_sha1.lower(),
            session_id=payload.session_id,
            run_frames=payload.run_frames,
        ))
    db.commit()
    logger.info("Saved auto personal best definition=%s user=%s score=%d", definition["id"], user.id, payload.score)
    return {"status": "ok", "improved": True, "personal_best": payload.score}


@admin_router.get("")
def admin_list_definitions(
    system: str = Query(default="", max_length=32),
    search: str = Query(default="", max_length=120),
    disabled: bool | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    settings_by_id = {row.definition_id: row for row in db.query(AutoScoreSetting).all()}
    globally_off = bool(settings_by_id.get(GLOBAL_SWITCH_ID) and settings_by_id[GLOBAL_SWITCH_ID].disabled)
    scored = {row[0] for row in db.query(AutoHighScore.definition_id).distinct().all()}
    needle = search.strip().lower()
    items = []
    for definition in list_definitions(system or None):
        setting = settings_by_id.get(definition["id"])
        is_off = bool(setting and setting.disabled)
        if disabled is not None and is_off != disabled:
            continue
        if needle and needle not in definition["title"].lower() and needle not in definition["id"].lower():
            continue
        items.append({
            "id": definition["id"], "system": definition["system"], "title": definition["title"],
            "disabled": is_off, "reason": setting.reason if setting else None,
            "has_scores": definition["id"] in scored,
        })
    return {"total": len(items), "items": items[offset:offset + limit], "attribution": attribution(), "globally_disabled": globally_off}


@global_router.put("")
def admin_set_global_switch(
    payload: AutoScoreSettingUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Switch every automatic scoreboard off (or back on) at once."""
    setting = db.get(AutoScoreSetting, GLOBAL_SWITCH_ID)
    if not setting:
        setting = AutoScoreSetting(definition_id=GLOBAL_SWITCH_ID)
        db.add(setting)
    setting.disabled = payload.disabled
    setting.reason = (payload.reason or None) if payload.disabled else None
    setting.updated_by = admin.id
    db.commit()
    logger.warning("All automatic scoreboards %s by admin %s", "disabled" if payload.disabled else "enabled", admin.id)
    return {"globally_disabled": setting.disabled}


@admin_router.patch("/{definition_id:path}")
def admin_update_definition(
    definition_id: str,
    payload: AutoScoreSettingUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if not get_definition(definition_id):
        raise HTTPException(status_code=404, detail="Unknown definition")
    setting = db.get(AutoScoreSetting, definition_id)
    if not setting:
        setting = AutoScoreSetting(definition_id=definition_id)
        db.add(setting)
    setting.disabled = payload.disabled
    setting.reason = (payload.reason or None) if payload.disabled else None
    setting.updated_by = admin.id
    db.commit()
    logger.info("Auto score definition %s %s by admin %s", definition_id, "disabled" if payload.disabled else "enabled", admin.id)
    return {"id": definition_id, "disabled": setting.disabled, "reason": setting.reason}
