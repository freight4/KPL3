import os
from dotenv import load_dotenv

import mysql.connector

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



# ==================================================
# 1. ENVIRONMENT VARIABLES
# ==================================================

load_dotenv(dotenv_path=r"..\.env")

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI")

SESSION_SECRET = os.getenv("SESSION_SECRET")

FRONTEND_URL = os.getenv(
    "FRONTEND_URL",
    "http://localhost:8501"
)

required_variables = {
    "DISCORD_CLIENT_ID": DISCORD_CLIENT_ID,
    "DISCORD_CLIENT_SECRET": DISCORD_CLIENT_SECRET,
    "DISCORD_REDIRECT_URI": DISCORD_REDIRECT_URI,
    "SESSION_SECRET": SESSION_SECRET
}

missing = [
    name for name, value in required_variables.items()
    if not value
]

if missing:
    raise RuntimeError(
        f"Missing environment variables: {', '.join(missing)}"
    )


# ==================================================
# 2. FASTAPI CONFIGURATION
# ==================================================

app = FastAPI(title="KPL Team Info")
login_tickets = {}
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="kpl_session",
    same_site="lax",
    https_only=False,  # Local HTTP development only
    max_age=604800
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8501",
        "http://localhost:4200"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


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

def retreive_team_info(discord_id:str):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute(
            """
            SELECT 
            p.pokemon_Name
            FROM Team t
            INNER JOIN Pokemon p
                ON t.dex_number = p.dex_number
            WHERE t.discord_id = %s
            """,
            (discord_id,)
        )

        team = cursor.fetchall()

        if not team:
            raise Exception("Unable to retrieve team information.")

        return team

    finally:
        cursor.close()
        connection.close()



@app.get("/team_info/{discord_id}")
def get_team(discord_id: str):
    try:
        team = retreive_team_info(discord_id)
        return {
            "success": True,
            "team": team
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



# ==================================================
# 7. Retreive All Team Info 
# ==================================================
@app.get("/teams")
def get_all_teams():
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT DISTINCT team_name
            FROM Team_Info
            WHERE team_name IS NOT NULL
              AND team_name != ''
            ORDER BY team_name
        """)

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