import os
import mysql.connector

from fastapi import APIRouter, Request, HTTPException
from dotenv import load_dotenv

from .draft_schema import DraftPickRequest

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
            SELECT role
            FROM Team_Info
            WHERE discord_id = %s
            """,
            (discord_id,)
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
            INSERT INTO Team (discord_id, dex_number)
            VALUES (%s, %s)
            """,
            (discord_id, pick.dex_number)
        )

        connection.commit()

        return {
            "success": True,
            "discord_id": discord_id,
            "dex_number": pick.dex_number,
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
            SELECT role
            FROM Team_Info
            WHERE discord_id = %s
            """,
            (discord_id,)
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

        # Delete draft pick into Team table
        cursor.execute(
            """
            DELETE FROM Team
            WHERE discord_id = %s AND dex_number = %s
            """,
            (discord_id, pick.dex_number)
        )

        connection.commit()

        return {
            "success": True,
            "discord_id": discord_id,
            "dex_number": pick.dex_number,
            "message": "Draft pick successfully deleted"
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
        connection.close()