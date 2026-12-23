import os
import mysql.connector

from fastapi import APIRouter, Request, HTTPException
from dotenv import load_dotenv

from .draft_schema import DraftPickRequest
from websocket_manager import manager

from config import (
    DISCORD_CLIENT_ID,
    DISCORD_CLIENT_SECRET,
    DISCORD_REDIRECT_URI,
    KPL_DB_HOST,
    KPL_DB_USERNAME,
    KPL_DB_PASSWORD
)



# ==================================================
# 1. ROUTER CONFIGURATION
# ==================================================

router = APIRouter()

# ==================================================
# 2. MYSQL CONNECTION
# ==================================================

def get_db_connection():

    return mysql.connector.connect(
        host=KPL_DB_HOST,
        user=KPL_DB_USERNAME,
        password=KPL_DB_PASSWORD,
        database="dbmaster"
    )


# ==================================================
# 3. SAVE DRAFT PICK
# ==================================================


@router.post("/draft/pick")
async def save_draft_pick(
    request: Request,
    pick: DraftPickRequest
):

    # Verify authenticated user
    user = request.session.get("user")

    if not user:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated"
        )

    discord_id = user.get("discord_id")

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:

        # Check user's role in Team_Info
        cursor.execute(
            """
            SELECT role, team_name
            FROM Team_Info
            WHERE discord_id = %s AND draft_season = %s
            """,
            (discord_id, pick.draft_season)
        )

        db_user = cursor.fetchone()

        if not db_user:
            raise HTTPException(
                status_code=404,
                detail="User not found"
            )

        if db_user["role"] == "Guest":
            raise HTTPException(
                status_code=403,
                detail="Guests cannot draft Pokémon"
            )

        # Insert draft pick into Team table
        cursor.execute(
            """
            INSERT INTO Team (discord_id, draft_season, pokemon_id)
            VALUES (%s, %s, %s)
            """,
            (discord_id, pick.draft_season, pick.pokemon_id)
        )

        connection.commit()

        # Broadcast draft pick to all connected users
        await manager.broadcast({
            "action": "pokemon_drafted",
            "discord_id": discord_id,
            "team_name": db_user["team_name"],
            "draft_season": pick.draft_season,
            "pokemon_id": pick.pokemon_id
        })

        return {
            "success": True,
            "discord_id": discord_id,
            "draft_season": pick.draft_season,
            "pokemon_id": pick.pokemon_id,
            "message": "Draft pick successfully saved"
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
        connection.close()


# ==================================================
# 4. DELETE DRAFT PICK
# ==================================================


@router.post("/draft/delete_pick")
async def delete_draft_pick(
    request: Request,
    pick: DraftPickRequest
):

    # Verify authenticated user
    user = request.session.get("user")

    if not user:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated"
        )

    discord_id = user.get("discord_id")

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:

        # Check user's role in Team_Info
        cursor.execute(
            """
            SELECT role, team_name
            FROM Team_Info
            WHERE discord_id = %s AND draft_season = %s
            """,
            (discord_id, pick.draft_season)
        )

        db_user = cursor.fetchone()

        if not db_user:
            raise HTTPException(
                status_code=404,
                detail="User not found"
            )

        if db_user["role"] == "Guest":
            raise HTTPException(
                status_code=403,
                detail="Guests cannot remove Pokémon"
            )

        # Delete draft pick from Team table
        cursor.execute(
            """
            DELETE FROM Team
            WHERE discord_id = %s
            AND draft_season = %s
            AND pokemon_id = %s
            """,
            (discord_id, pick.draft_season, pick.pokemon_id)
        )

        connection.commit()

        # Broadcast deletion to connected browsers
        await manager.broadcast({
            "action": "pokemon_removed",
            "discord_id": discord_id,
            "team_name": db_user["team_name"],
            "draft_season": pick.draft_season,
            "pokemon_id": pick.pokemon_id
        })

        return {
            "success": True,
            "discord_id": discord_id,
            "draft_season": pick.draft_season,
            "pokemon_id": pick.pokemon_id,
            "message": "Draft pick successfully deleted"
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
        connection.close()

        ###########
def retreive_team_info(season):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute(
            """
            SELECT
                t.discord_id,
                t.pokemon_id,
                p.name AS pokemon_Name,
                ti.team_name
            FROM Team t
            INNER JOIN Pokemon p
                ON p.draft_season = t.draft_season
                AND p.pokemon_id = t.pokemon_id
            INNER JOIN Team_Info ti
                ON ti.discord_id = t.discord_id
                AND ti.draft_season = t.draft_season
            WHERE t.draft_season = %s
            ORDER BY ti.team_name, p.num, t.pokemon_id
            """,
            (season,)
        )

        rows = cursor.fetchall()

        # Group drafted Pokemon by team
        drafted_teams = {}

        for row in rows:

            team_name = row["team_name"]

            if team_name not in drafted_teams:
                drafted_teams[team_name] = []

            drafted_teams[team_name].append({
                "discord_id": row["discord_id"],
                "pokemon_id": row["pokemon_id"],
                "pokemon_Name": row["pokemon_Name"]
            })

        return drafted_teams

    finally:
        cursor.close()
        connection.close()

@router.get("/draft/teams")
def get_drafted_teams(season: str):

    try:
        teams = retreive_team_info(season)

        return {
            "success": True,
            "teams": teams
        }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=str(e)
        )