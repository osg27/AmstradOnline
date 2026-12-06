from pydantic import BaseModel, Field


class AutoScoreSubmit(BaseModel):
    definition_id: str = Field(min_length=1, max_length=96)
    rom_sha1: str = Field(pattern=r"^[0-9a-fA-F]{40}$")
    score: int = Field(ge=0)
    session_id: str = Field(min_length=1, max_length=128)
    # Evidence from the in-browser tracker: the run was seen starting from score 0
    # and lasted this many emulated frames.
    started_at_zero: bool
    # The ROM is another version of the game, matched by title instead of SHA-1.
    title_match: bool = False
    run_frames: int = Field(ge=0, le=10**9)


class AutoScoreSettingUpdate(BaseModel):
    disabled: bool
    reason: str | None = Field(default=None, max_length=255)
