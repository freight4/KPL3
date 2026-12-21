from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

import os
from pathlib import Path
from Discord_API.Discord_API import router as discord_auth_router
from Draft.draft_api import router as draft_router
from Team_Info_API.Team_Info_API import router as team_router
from Pokemon_API.pokemon_api import router as pokemon_router
from League_API.season_api import router as season_router
from League_API.schedule_api import router as schedule_router
from League_API.match_api import router as match_router
from League_API.standings_api import router as standings_router
from League_API.playoffs_api import router as playoffs_router
from League_API.reminders_api import router as reminders_router
from config import SESSION_SECRET, FRONTEND_URL
from websocket_manager import manager




app = FastAPI(title="FPSL API")



# Health Check Endpoints
@app.get("/")
async def root():
    return {"status": "healthy", "service": "KPL API"}


@app.get("/health")
async def health():
    return {"status": "healthy"}


# Session Middleware
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="kpl_session",
    same_site="lax",
    https_only=False,
    max_age=604800
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8501",
        "http://localhost:4200",
        FRONTEND_URL
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


# WebSocket Endpoint
@app.websocket("/ws/draft")
async def draft_websocket(websocket: WebSocket):

    await manager.connect(websocket)

    try:
        while True:
            await websocket.receive_text()

    except WebSocketDisconnect:
        manager.disconnect(websocket)

# Register APIs
app.include_router(discord_auth_router)
app.include_router(draft_router)
app.include_router(team_router)
app.include_router(pokemon_router)
app.include_router(season_router)
app.include_router(schedule_router)
app.include_router(match_router)
app.include_router(standings_router)
app.include_router(playoffs_router)
app.include_router(reminders_router)