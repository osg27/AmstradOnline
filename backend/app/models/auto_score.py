from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, func

from app.core.database import Base


class AutoScoreSetting(Base):
    """Administrator switch for one imported definition. No row means enabled."""
    __tablename__ = "auto_score_settings"

    definition_id = Column(String(96), primary_key=True)
    disabled = Column(Boolean, nullable=False, default=False, server_default="false")
    reason = Column(String(255), nullable=True)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AutoHighScore(Base):
    """Personal best per user and definition, read from emulated RAM."""
    __tablename__ = "auto_high_scores"
    __table_args__ = (UniqueConstraint("user_id", "definition_id", name="uq_auto_high_score_user_definition"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    definition_id = Column(String(96), nullable=False, index=True)
    system = Column(String(32), nullable=False, index=True)
    score = Column(BigInteger, nullable=False, index=True)
    rom_sha1 = Column(String(40), nullable=False)
    session_id = Column(String(128), nullable=False)
    run_frames = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
