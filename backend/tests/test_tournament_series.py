from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.tournament import TournamentSeries
from app.api.routes.tournament_series import (
    SeriesCreate, compute_standings, create_series, delete_series, join_series, placement_points,
    series_details, series_rounds,
)
from app.api.routes.tournaments import (
    enrol_new_tournament, load_series_for_new_round, my_tournaments, public_tournaments,
    round_window, series_round_fields, utc_now,
)
from app.core.database import Base
from app.models.tournament import Tournament, TournamentEntry, TournamentScore
from app.models.user import User


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def add_user(db, name, plan="FREE"):
    user = User(username=name, email=f"{name}@example.com", password_hash="x", plan=plan, email_verified=True)
    db.add(user)
    db.commit()
    return user


def add_round(db, series, creator, code):
    start, end, public = round_window(series, 1, True)
    tournament = Tournament(
        code=code, name=code, creator_user_id=creator.id, rom_name=code.lower(), display_name=code,
        is_public=public, starts_at=start, ends_at=end, **series_round_fields(series, db),
    )
    db.add(tournament)
    db.flush()
    enrol_new_tournament(db, tournament, series, creator)
    db.commit()
    return tournament


def score(db, tournament, user, value):
    db.add(TournamentScore(tournament_id=tournament.id, user_id=user.id, score=value, session_id="s"))
    db.commit()


def test_free_user_cannot_create_series(db):
    with pytest.raises(HTTPException) as error:
        create_series(SeriesCreate(name="Free series", duration_hours=24), add_user(db, "free"), db)
    assert error.value.status_code == 403


def test_series_is_capped_at_five_rounds_and_hidden_from_tournament_lists(db):
    vip = add_user(db, "vip", "SUPPORTER")
    created = create_series(SeriesCreate(name="Big series", duration_hours=24), vip, db)
    series = db.query(TournamentSeries).filter_by(code=created["code"]).one()
    for index in range(5):
        add_round(db, load_series_for_new_round(series.code, vip, db), vip, f"GAME{index}")
    with pytest.raises(HTTPException) as error:
        load_series_for_new_round(series.code, vip, db)
    assert error.value.status_code == 409
    assert my_tournaments(vip, db) == []
    assert public_tournaments(vip, db) == []
    assert [item.round_order for item in series_rounds(series, db)] == [1, 2, 3, 4, 5]


def test_only_creator_or_admin_can_add_rounds(db):
    vip = add_user(db, "vip", "SUPPORTER")
    other = add_user(db, "other", "SUPPORTER")
    created = create_series(SeriesCreate(name="Mine only", duration_hours=24), vip, db)
    with pytest.raises(HTTPException) as error:
        load_series_for_new_round(created["code"], other, db)
    assert error.value.status_code == 403


def test_standings_add_placement_points_and_share_ties(db):
    vip = add_user(db, "vip", "SUPPORTER")
    ann, bob, cat = add_user(db, "ann"), add_user(db, "bob"), add_user(db, "cat")
    created = create_series(SeriesCreate(name="Points", duration_hours=24), vip, db)
    series = db.query(TournamentSeries).filter_by(code=created["code"]).one()
    first = add_round(db, series, vip, "AAA")
    second = add_round(db, series, vip, "BBB")
    for user in (ann, bob, cat):
        join_series(series.code, user, db)
    # Round 1: ann 900, bob 500, cat 500 (tie for 2nd). Round 2: cat 70, ann 60, bob none.
    score(db, first, ann, 900); score(db, first, bob, 500); score(db, first, cat, 500)
    score(db, second, cat, 70); score(db, second, ann, 60)
    table = {row["username"]: row for row in compute_standings(series, series_rounds(series, db), db)}
    assert table["ann"]["points"] == 10 + 8
    assert table["cat"]["points"] == 8 + 10
    assert table["bob"]["points"] == 8
    assert table["vip"]["points"] == 0
    assert table["ann"]["rank"] == table["cat"]["rank"] == 1
    assert table["ann"]["wins"] == 1 and table["cat"]["wins"] == 1
    assert table["bob"]["rank"] == 3


def test_late_round_enrols_existing_members_and_join_enrols_all_rounds(db):
    vip = add_user(db, "vip", "SUPPORTER")
    ann = add_user(db, "ann")
    created = create_series(SeriesCreate(name="Late", duration_hours=24), vip, db)
    series = db.query(TournamentSeries).filter_by(code=created["code"]).one()
    first = add_round(db, series, vip, "AAA")
    join_series(series.code, ann, db)
    second = add_round(db, series, vip, "BBB")
    for tournament in (first, second):
        assert db.query(TournamentEntry).filter_by(tournament_id=tournament.id, user_id=ann.id).count() == 1
    detail = series_details(series.code, ann, db)
    assert detail["joined"] and detail["round_count"] == 2 and detail["ready"]


def test_delete_series_removes_rounds(db):
    vip = add_user(db, "vip", "SUPPORTER")
    created = create_series(SeriesCreate(name="Gone", duration_hours=24), vip, db)
    series = db.query(TournamentSeries).filter_by(code=created["code"]).one()
    add_round(db, series, vip, "AAA")
    delete_series(series.code, vip, db)
    assert db.query(Tournament).count() == 0


def test_placement_points_table():
    assert [placement_points(rank) for rank in (1, 2, 3, 8, 9, 40)] == [10, 8, 6, 1, 1, 1]
