from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.routes.admin import delete_user
from app.core.database import Base
from app.models.score import Score
from app.models.tournament import (
    Tournament, TournamentEntry, TournamentNotification, TournamentScore,
)
from app.models.user import User


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enforce_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def add_user(db, name, role="user"):
    user = User(username=name, email=f"{name}@example.com", password_hash="unused",
                email_verified=True, role=role)
    db.add(user)
    db.commit()
    return user


def test_admin_can_delete_user_with_scores_and_tournaments(db):
    admin = add_user(db, "boss", role="admin")
    creator = add_user(db, "creator")
    player = add_user(db, "player")
    now = datetime.now(timezone.utc)
    tournament = Tournament(
        code="ABC123", name="Cup", creator_user_id=creator.id, rom_name="dkong",
        display_name="Donkey Kong", starts_at=now, ends_at=now + timedelta(days=1),
    )
    db.add(tournament)
    db.commit()
    db.add_all([
        Score(user_id=creator.id, game="dkong", system="arcade", score=10),
        Score(user_id=creator.id, game="pacman", system="arcade", score=20),
        TournamentEntry(tournament_id=tournament.id, user_id=creator.id),
        TournamentEntry(tournament_id=tournament.id, user_id=player.id),
        TournamentScore(tournament_id=tournament.id, user_id=player.id, score=99, session_id="s1"),
        TournamentNotification(tournament_id=tournament.id, recipient_user_id=creator.id,
                               actor_user_id=player.id, actor_score=99),
    ])
    db.commit()

    delete_user(creator.id, db, admin)

    assert db.query(User).filter(User.id == creator.id).first() is None
    assert db.query(Tournament).count() == 0
    assert db.query(TournamentEntry).count() == 0
    assert db.query(TournamentScore).count() == 0
    assert db.query(TournamentNotification).count() == 0
    assert db.query(Score).count() == 0
    assert db.query(User).filter(User.id == player.id).first() is not None


def test_deleting_a_player_keeps_other_players_tournament_data(db):
    admin = add_user(db, "boss", role="admin")
    creator = add_user(db, "creator")
    player = add_user(db, "player")
    now = datetime.now(timezone.utc)
    tournament = Tournament(
        code="XYZ789", name="Cup", creator_user_id=creator.id, rom_name="dkong",
        display_name="Donkey Kong", starts_at=now, ends_at=now + timedelta(days=1),
    )
    db.add(tournament)
    db.commit()
    db.add_all([
        TournamentEntry(tournament_id=tournament.id, user_id=creator.id),
        TournamentEntry(tournament_id=tournament.id, user_id=player.id),
        TournamentScore(tournament_id=tournament.id, user_id=player.id, score=99, session_id="s1"),
        TournamentNotification(tournament_id=tournament.id, recipient_user_id=creator.id,
                               actor_user_id=player.id, actor_score=99),
    ])
    db.commit()

    delete_user(player.id, db, admin)

    assert db.query(Tournament).count() == 1
    assert db.query(TournamentEntry).count() == 1
    assert db.query(TournamentScore).count() == 0
    assert db.query(TournamentNotification).count() == 0


def test_admin_stats_lists_developer_flag(db):
    from app.api.routes.admin import get_admin_stats
    from app.models.developer_game import DeveloperProfile

    admin = add_user(db, "boss", "admin")
    dev = add_user(db, "dev")
    other = add_user(db, "plain")
    db.add(DeveloperProfile(user_id=dev.id, enabled=True))
    db.commit()

    stats = get_admin_stats(db=db, admin_user=admin)
    flags = {u["username"]: u["developer"] for u in stats["recent_users"]}
    assert flags["dev"] is True
    assert flags["plain"] is False
