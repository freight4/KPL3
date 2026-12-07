import json

import mysql.connector
from fastapi import APIRouter, HTTPException

from config import (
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
# 3. GET A SEASON'S POKEMON
# ==================================================

def to_pokemon(row):
    """Pokemon table row -> the shape the app's Pokemon class constructor reads (camelCase)."""
    return {
        "id": row["pokemon_id"],
        "name": row["name"],
        "num": row["num"],
        "forme": row["forme"] or "",
        "isMega": bool(row["is_mega"]),
        "tier": row["tier"],
        "formatName": row["format_name"],
        "draftSeason": row["draft_season"],
        "tierCostCustom": row["tier_cost_custom"],
        "types": json.loads(row["types"]),
        "abilities": json.loads(row["abilities"]),
        "baseStats": json.loads(row["base_stats"]),
        "learnset": json.loads(row["learnset"]),
        "tierCostExternalList": json.loads(row["tier_cost_external_list"]),
    }


@router.get("/pokemon")
def get_pokemon(season: str):

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute(
            """
            SELECT *
            FROM Pokemon
            WHERE draft_season = %s
            ORDER BY num, pokemon_id
            """,
            (season,)
        )

        rows = cursor.fetchall()

        if not rows:
            raise HTTPException(
                status_code=404,
                detail=f"No Pokemon loaded for season {season}"
            )

        return [to_pokemon(row) for row in rows]

    finally:
        cursor.close()
        connection.close()
