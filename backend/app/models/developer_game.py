from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, func
from app.core.database import Base


class DeveloperProfile(Base):
    __tablename__ = 'developer_profiles'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    enabled = Column(Boolean, nullable=False, default=True)


class DeveloperGame(Base):
    __tablename__ = 'developer_games'
    id = Column(String(32), primary_key=True)
    owner_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    title = Column(String(120), nullable=False)
    system = Column(String(32), nullable=False)
    description = Column(Text, nullable=False, default='')
    purchase_url = Column(String(2048), nullable=False, default='')
    demo_seconds = Column(Integer, nullable=True)  # NULL means unlimited.
    ai_use = Column(String(20), nullable=True)  # none / assisted / assets / created; NULL = not declared (older uploads).
    asset_key = Column(String(32), nullable=False)
    asset_hash = Column(String(64), nullable=False)
    entrypoint = Column(String(512), nullable=False)
    published = Column(Boolean, nullable=False, default=False)
    approved = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DeveloperSession(Base):
    __tablename__ = 'developer_sessions'
    id = Column(String(32), primary_key=True)
    game_id = Column(String(32), ForeignKey('developer_games.id'), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    status = Column(String(20), nullable=False, default='starting')
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Play-session accounting (nullable/defaulted so existing rows stay valid).
    started_at = Column(DateTime(timezone=True), nullable=True)   # emulator confirmed loaded
    expires_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    fetches = Column(Integer, nullable=False, default=0)
    preview = Column(Boolean, nullable=False, default=False)
