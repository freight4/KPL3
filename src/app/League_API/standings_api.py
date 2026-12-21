"""Standings (computed from final regular-season scores) and the live tiebreak draw."""

import random

from fastapi import APIRouter, HTTPException, Request

from auth_guard import get_db_connection, require_admin

from . import league_store as store
from .league_schema import DrawRequest
from .playoffs_api import refresh_projection

router = APIRouter()


@router.get("/standings/{season}")
def get_standings(season: str):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rows = store.season_standings(cursor, season)
        settings = store.get_settings(cursor, season)
    finally:
        cursor.close()
        connection.close()
    return {"season": season, "tiebreakers": settings["tiebreakers"], "standings": rows}


@router.post("/standings/{season}/draw")
def run_draw(season: str, body: DrawRequest, request: Request):
    """Admin, with the coaches gathered: randomly order a tie that no tiebreaker could settle.

    Only allowed for a group the standings currently show as "draw pending". The result is stored per team in
    Team_Info.tiebreak_rank (lower wins), numbered after the highest rank already used this season, so every
    rank stays unique. It keeps applying to any tie in which every team has a rank.
    """
    require_admin(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rows = store.season_standings(cursor, season)
        pending_groups = {frozenset(r["tie_group"]) for r in rows if r["draw_pending"]}
        if frozenset(body.discord_ids) not in pending_groups:
            raise HTTPException(409, "These teams are not currently tied with a draw pending.")

        order = list(body.discord_ids)
        random.SystemRandom().shuffle(order)

        cursor.execute(
            "SELECT COALESCE(MAX(tiebreak_rank), 0) AS top FROM Team_Info WHERE draft_season = %s FOR UPDATE",
            (season,)
        )
        start = cursor.fetchone()["top"] + 1
        for i, team in enumerate(order):
            cursor.execute(
                "UPDATE Team_Info SET tiebreak_rank = %s WHERE discord_id = %s AND draft_season = %s",
                (start + i, team, season)
            )
        refresh_projection(cursor, season)
        connection.commit()
        return {"success": True, "order": order}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.delete("/standings/{season}/draw")
def clear_draw(season: str, request: Request):
    """Admin: clear every random-draw result for the season."""
    require_admin(request, season)
    connection = get_db_connection()
    cursor = connection.cursor()
    try:
        cursor.execute("UPDATE Team_Info SET tiebreak_rank = NULL WHERE draft_season = %s", (season,))
        cleared = cursor.rowcount
        connection.commit()
        return {"success": True, "cleared": cleared}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
