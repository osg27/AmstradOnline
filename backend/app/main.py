from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.admin import router as admin_router
from app.api.routes.developer_showcase import router as developer_showcase_router
from app.api.routes.amiga_scores import router as amiga_scores_router
from app.api.routes.auto_scores import admin_router as auto_scores_admin_router, global_router as auto_scores_global_router, router as auto_scores_router
from app.api.routes.auth import router as auth_router
from app.api.routes.feedback import router as feedback_router
from app.api.routes.link_games import router as link_games_router
from app.api.routes.library_media import router as library_media_router
from app.api.routes.game_sources import router as game_sources_router
from app.api.routes.mame import router as mame_router
from app.api.routes.profile import router as profile_router
from app.api.routes.retroachievements_play import router as retroachievements_play_router
from app.api.routes.retroachievements_mame_preview import router as retroachievements_mame_preview_router
from app.api.routes.rooms import router as rooms_router
from app.api.routes.scores import router as scores_router
from app.api.routes.social import router as social_router
from app.api.routes.tournaments import router as tournaments_router
from app.api.routes.arcade_samples import router as arcade_samples_router
from app.core.config import settings
from app.core.database import Base, engine
from app.core.migrations import ensure_runtime_columns
from app.websockets.signaling import router as signaling_router

Base.metadata.create_all(bind=engine)
ensure_runtime_columns(engine)

app = FastAPI(title="Old Style Gaming API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check():
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(amiga_scores_router)
app.include_router(auto_scores_router)
app.include_router(auto_scores_admin_router)
app.include_router(auto_scores_global_router)
app.include_router(rooms_router)
app.include_router(feedback_router)
app.include_router(library_media_router)
app.include_router(link_games_router)
app.include_router(game_sources_router)
# Production proxies /auth/ to FastAPI; /library/ also serves the React page.
app.include_router(game_sources_router, prefix="/auth")
app.include_router(mame_router)
app.include_router(mame_router, prefix="/scores")
app.include_router(profile_router)
app.include_router(retroachievements_play_router)
app.include_router(retroachievements_mame_preview_router)
app.include_router(admin_router)
app.include_router(developer_showcase_router)
app.include_router(scores_router)
app.include_router(social_router)
app.include_router(tournaments_router)
app.include_router(arcade_samples_router)
app.include_router(arcade_samples_router, prefix="/auth")
app.include_router(tournaments_router, prefix="/auth")
app.include_router(signaling_router)
