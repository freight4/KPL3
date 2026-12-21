"""Shared database connection and access checks for the league APIs.

Roles come from Team_Info.role (Admin / Player / Guest) for the user's row in the active season. The role
is read from the database on every request rather than from the session, so a role changed in the
database takes effect without the user logging in again.
"""

import mysql.connector
from fastapi import HTTPException, Request

from config import ACTIVE_SEASON, KPL_DB_HOST, KPL_DB_PASSWORD, KPL_DB_USERNAME


def get_db_connection():
    return mysql.connector.connect(
        host=KPL_DB_HOST,
        user=KPL_DB_USERNAME,
        password=KPL_DB_PASSWORD,
        database="dbmaster"
    )


def current_user(request: Request, season: str = ACTIVE_SEASON) -> dict | None:
    """The logged-in user's Team_Info row for `season`, or None if not logged in.

    Raises 403 if the user is logged in but has no row for that season.
    """
    session_user = request.session.get("user")
    if not session_user:
        return None

    discord_id = session_user.get("discord_id")
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT discord_id, draft_season, discord_name, team_name, role
            FROM Team_Info
            WHERE discord_id = %s AND draft_season = %s
            """,
            (discord_id, season)
        )
        row = cursor.fetchone()
    finally:
        cursor.close()
        connection.close()

    if not row:
        raise HTTPException(status_code=403, detail=f"You are not registered for season {season}.")
    return row


def require_user(request: Request, season: str = ACTIVE_SEASON) -> dict:
    user = current_user(request, season)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_admin(request: Request, season: str = ACTIVE_SEASON) -> dict:
    user = require_user(request, season)
    if user["role"] != "Admin":
        raise HTTPException(status_code=403, detail="Admin only")
    return user


def require_coach_of(request: Request, match: dict) -> dict:
    """Allow an Admin, or a Player who is one of the two teams in `match`."""
    user = require_user(request, match["draft_season"])
    if user["role"] == "Admin":
        return user
    if user["role"] == "Player" and user["discord_id"] in (match.get("home_id"), match.get("away_id")):
        return user
    raise HTTPException(status_code=403, detail="Only the two coaches in this match or an admin can do that.")
