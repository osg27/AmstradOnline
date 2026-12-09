from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.scores import get_recent_scores
from app.core.database import Base
from app.models.auto_score import AutoHighScore, AutoScoreSetting
from app.models.user import User


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def add_score(db, user, definition_id, system, score, minutes_ago):
    db.add(AutoHighScore(
        user_id=user.id, definition_id=definition_id, system=system, score=score,
        rom_sha1="0" * 40, session_id="s",
        created_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago),
    ))


def test_recent_feed_includes_console_scores_and_skips_unknown_games(db):
    user = User(username="ann", email="ann@example.com", password_hash="x", email_verified=True)
    db.add(user)
    db.commit()
    add_score(db, user, "mastersystem:AddamsFamily", "mastersystem", 1200, 5)
    add_score(db, user, "not-a-real-definition", "nes", 50, 1)
    db.commit()

    feed = get_recent_scores(limit=10, db=db)

    assert [(e.username, e.system, e.system_name, e.game_name, e.score) for e in feed] == [
        ("ann", "mastersystem", "Master System", "Addams Family", 1200),
    ]


def test_recent_feed_hides_disabled_console_definitions(db):
    user = User(username="bob", email="bob@example.com", password_hash="x", email_verified=True)
    db.add(user)
    db.commit()
    add_score(db, user, "mastersystem:AddamsFamily", "mastersystem", 1200, 5)
    db.add(AutoScoreSetting(definition_id="mastersystem:AddamsFamily", disabled=True))
    db.commit()

    assert get_recent_scores(limit=10, db=db) == []
