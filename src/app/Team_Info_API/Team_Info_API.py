import os
from dotenv import load_dotenv

import mysql.connector

from fastapi import APIRouter, Request, HTTPException
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from starlette.middleware.sessions import SessionMiddleware

from authlib.integrations.starlette_client import OAuth
from authlib.integrations.base_client.errors import MismatchingStateError

import secrets
import time
from fastapi.responses import HTMLResponse
import json

from config import (
    DISCORD_CLIENT_ID,
    DISCORD_CLIENT_SECRET,
    DISCORD_REDIRECT_URI,
    KPL_DB_HOST,
    KPL_DB_USERNAME,
    KPL_DB_PASSWORD,
    ACTIVE_SEASON
)
# ==================================================
# 1. ENVIRONMENT VARIABLES
# ==================================================



required_variables = {
    "DISCORD_CLIENT_ID": DISCORD_CLIENT_ID,
    "DISCORD_CLIENT_SECRET": DISCORD_CLIENT_SECRET,
    "DISCORD_REDIRECT_URI": DISCORD_REDIRECT_URI
}



# ==================================================
# 2. ROUTER CONFIGURATION
# ==================================================

router = APIRouter()


# ==================================================
# 3. DISCORD OAUTH CONFIGURATION
# ==================================================

oauth = OAuth()

oauth.register(
    name="discord",
    client_id=DISCORD_CLIENT_ID,
    client_secret=DISCORD_CLIENT_SECRET,

    authorize_url="https://discord.com/oauth2/authorize",
    access_token_url="https://discord.com/api/oauth2/token",
    api_base_url="https://discord.com/api/v10/",

    client_kwargs={
        "scope": "identify email"
    }
)


# ==================================================
# 4. MYSQL CONNECTION
# ==================================================

def get_db_connection():

    return mysql.connector.connect(
        host=os.getenv("KPL_DB_HOST"),
        user=os.getenv("KPL_DB_USERNAME"),
        password=os.getenv("KPL_DB_PASSWORD"),
        database="dbmaster"
    )


# ==================================================
# 5. Retreive All Team Info 
# ==================================================
def retreive_team_info(season, discord_id=None):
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
                AND (%s IS NULL OR t.discord_id = %s)
            ORDER BY ti.team_name, p.num, t.pokemon_id
            """,
            (season, discord_id, discord_id)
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

@router.get("/teams_pokemon")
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

@router.get("/team_info/{discord_id}")
def get_team(discord_id: str, season: str):
    try:
        team = retreive_team_info(season, discord_id)
        return {
            "success": True,
            "team": team
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



# ==================================================
# 7. Retreive All Team Info 
# ==================================================
@router.get("/teams")
def get_all_teams():
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT DISTINCT t.team_name
            FROM Team_Info t
            WHERE t.draft_season = %s
              AND t.team_name IS NOT NULL
              AND t.team_name != ''
            ORDER BY t.team_name
        """, (ACTIVE_SEASON,))

        teams = cursor.fetchall()

        return {
            "teams": [
                {
                    "name": team["team_name"]
                }
                for team in teams
            ]
        }

    finally:
        cursor.close()
        connection.close()