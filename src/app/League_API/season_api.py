"""Active season and per-season league settings."""

from fastapi import APIRouter, HTTPException, Request

from auth_guard import get_db_connection, require_admin
from config import ACTIVE_SEASON

from . import league_store as store
from .league_schema import SettingsUpdate
from .standings import ALL_TIEBREAKERS, DEFAULT_TIEBREAKERS, TIEBREAKER_LABELS

router = APIRouter()


@router.get("/season/active")
def get_active_season():
    return {"season": ACTIVE_SEASON}


@router.get("/season/{season}/settings")
def get_settings(season: str):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        settings = store.get_settings(cursor, season)
    finally:
        cursor.close()
        connection.close()
    return {
        **settings,
        "tiebreaker_labels": TIEBREAKER_LABELS,
        "default_tiebreakers": DEFAULT_TIEBREAKERS,
    }


@router.put("/season/{season}/settings")
def update_settings(season: str, body: SettingsUpdate, request: Request):
    require_admin(request)

    if body.tiebreakers is not None:
        unknown = [c for c in body.tiebreakers if c not in ALL_TIEBREAKERS]
        if unknown:
            raise HTTPException(400, f"Unknown tiebreakers: {', '.join(unknown)}")
        if len(set(body.tiebreakers)) != len(body.tiebreakers):
            raise HTTPException(400, "Each tiebreaker can appear only once.")

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        current = store.get_settings(cursor, season)
        rule_fields = body.model_dump(exclude={"locked"}, exclude_none=True)
        if current["locked"] and body.locked is not False and "tiebreakers" in rule_fields:
            raise HTTPException(409, "The season's rules are locked. Unlock them first to change the tiebreakers.")
        store.upsert_settings(cursor, season, **body.model_dump(exclude_none=True))
        connection.commit()
        return store.get_settings(cursor, season)
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.get("/season/{season}/teams")
def get_season_teams(season: str):
    """Coaches in the season, with how many Pokemon each has drafted (for the schedule form)."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        teams = store.season_teams(cursor, season)
        cursor.execute(
            "SELECT discord_id, COUNT(*) AS picks FROM Team WHERE draft_season = %s GROUP BY discord_id",
            (season,)
        )
        picks = {r["discord_id"]: r["picks"] for r in cursor.fetchall()}
    finally:
        cursor.close()
        connection.close()
    return {
        "teams": [
            {**t, "picks": picks.get(t["discord_id"], 0)}
            for t in teams.values()
        ]
    }
