from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, func

from app.core.database import Base


class TournamentSeries(Base):
    """A 2-5 game series. Each round is an ordinary Tournament row; standings add placement points."""
    __tablename__ = "tournament_series"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(12), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    creator_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    is_public = Column(Boolean, nullable=False, default=True, server_default="true")
    starts_at = Column(DateTime(timezone=True), nullable=False, index=True)
    ends_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TournamentSeriesEntry(Base):
    __tablename__ = "tournament_series_entries"
    __table_args__ = (UniqueConstraint("series_id", "user_id", name="uq_tournament_series_entry_user"),)

    id = Column(Integer, primary_key=True, index=True)
    series_id = Column(Integer, ForeignKey("tournament_series.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    joined_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Tournament(Base):
    __tablename__ = "tournaments"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(12), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    creator_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    rom_name = Column(String(64), nullable=False, index=True)
    display_name = Column(String(255), nullable=False)
    rom_file_name = Column(String(255), nullable=True)
    # Console tournaments (NES, SNES, Mega Drive, Master System) use an automatic scoreboard
    # definition. All three stay empty for arcade tournaments.
    system = Column(String(32), nullable=True)
    definition_id = Column(String(96), nullable=True, index=True)
    rom_hashes = Column(String(400), nullable=True)
    # Set when this tournament is one round of a multi-game series (see TournamentSeries).
    series_id = Column(Integer, ForeignKey("tournament_series.id"), nullable=True, index=True)
    round_order = Column(Integer, nullable=True)
    is_public = Column(Boolean, nullable=False, default=True, server_default="true")
    starts_at = Column(DateTime(timezone=True), nullable=False, index=True)
    ends_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TournamentEntry(Base):
    __tablename__ = "tournament_entries"
    __table_args__ = (UniqueConstraint("tournament_id", "user_id", name="uq_tournament_entry_user"),)

    id = Column(Integer, primary_key=True, index=True)
    tournament_id = Column(Integer, ForeignKey("tournaments.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    joined_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TournamentScore(Base):
    __tablename__ = "tournament_scores"
    __table_args__ = (UniqueConstraint("tournament_id", "user_id", name="uq_tournament_score_user"),)

    id = Column(Integer, primary_key=True, index=True)
    tournament_id = Column(Integer, ForeignKey("tournaments.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    score = Column(Integer, nullable=False, index=True)
    initials = Column(String(16), nullable=True)
    attempts = Column(Integer, nullable=False, default=1, server_default="1")
    session_id = Column(String(128), nullable=False)
    achieved_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TournamentNotification(Base):
    __tablename__ = "tournament_notifications"

    id = Column(Integer, primary_key=True, index=True)
    tournament_id = Column(Integer, ForeignKey("tournaments.id"), nullable=False, index=True)
    recipient_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    actor_score = Column(Integer, nullable=False)
    is_read = Column(Boolean, nullable=False, default=False, server_default="false", index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
