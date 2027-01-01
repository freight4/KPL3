"""Draft tab: picks and the board, plus the admin's draft controls: Start draft and Undo last pick (on the Draft
tab), the draft order and Reset draft (on the Admin page). The board is every pick slot in snake order, kept current after swaps and trades. Picks and swaps are roster transactions and run through transactions.py; in-draft swaps use the
Free Agents tab's POST /fa/swap, which knows the draft phase.
"""

import json

from fastapi import APIRouter, HTTPException, Request
from websocket_manager import manager

from auth_guard import get_db_connection, require_admin, require_user
from transactions import (
    build_board,
    count_picks,
    ensure_settings_row,
    execute,
    league_stamp,
    load_owners,
    load_rules,
    rosters_from,
    season_state,
    season_teams,
)


from .draft_schema import DraftOrderRequest, DraftPickRequest, DraftResetRequest, DraftStartRequest, DraftUndoRequest

router = APIRouter()


# ==================================================================================================
# Board
# ==================================================================================================


@router.get("/draft/board")
def get_board(season: str):
    """The draft order and every pick slot, plus each team's current roster.

    picks[]: pick_number, round, team_id, team_name, drafted_pokemon_id (the original pick) and
    current_pokemon_id (what's in that slot now, after swaps and trades), swapped, picked_at.
    """
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rules = load_rules(cursor, season)
        teams = season_teams(cursor, season)
        state = season_state(cursor, season, rules)
        slots = build_board(cursor, season, rules)
        rosters = rosters_from(load_owners(cursor, season))
    finally:
        cursor.close()
        connection.close()

    def name(team_id):
        team = teams.get(team_id)
        return (team["team_name"] or team["discord_name"]) if team else None

    clock = state["on_the_clock"]
    return {
        "season": season,
        **state,
        "on_the_clock": {**clock, "team_name": name(clock["team_id"])} if clock else None,
        "draft_order": [{"team_id": t, "team_name": name(t)} for t in rules["draft_order"] or []],
        "picks": [
            {
                **slot,
                "team_name": name(slot["team_id"]),
                "swapped": slot["drafted_pokemon_id"] is not None
                           and slot["current_pokemon_id"] != slot["drafted_pokemon_id"],
            }
            for slot in slots
        ],
        "teams": [
            {
                "team_id": t["team_id"],
                "team_name": t["team_name"],
                "discord_id": t["discord_id"],
                "role": t["role"],
                "roster": sorted(rosters.get(t["team_id"], set())),
            }
            for t in teams.values()
        ],
    }


# ==================================================================================================
# Draft order (admin)
# ==================================================================================================


@router.post("/draft/order")
async def set_draft_order(body: DraftOrderRequest, request: Request):
    """Save the round-1 order. The Admin page shuffles and previews it without saving; this can be called again
    (a new shuffle, a manual reorder, other teams) until an admin presses Start draft."""
    require_admin(request, body.season)
    if len(set(body.team_ids)) != len(body.team_ids):
        raise HTTPException(400, "Each team can appear only once in the draft order.")

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        ensure_settings_row(cursor, body.season)
        rules = load_rules(cursor, body.season, for_update=True)
        if rules["draft_started_at"] or rules["draft_ended_at"] or count_picks(cursor, body.season):
            raise HTTPException(409, "The draft has started, so its order can't change. Reset the draft to start over.")
        teams = season_teams(cursor, body.season)
        unknown = [t for t in body.team_ids if t not in teams]
        if unknown:
            raise HTTPException(400, f"Not teams in season {body.season}: {unknown}")
        guests = [teams[t]["discord_name"] for t in body.team_ids if teams[t]["role"] == "Guest"]
        if guests:
            raise HTTPException(400, f"Guests can't be in the draft: {', '.join(guests)}")
        cursor.execute(
            "UPDATE Season_Settings SET draft_order = %s WHERE draft_season = %s",
            (json.dumps(body.team_ids), body.season)
        )
        connection.commit()

        await manager.broadcast({
                            "action": "pokemon_drafted"
                
                })
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
    return get_board(body.season)


@router.post("/draft/start")
async def start_draft(body: DraftStartRequest, request: Request):
    """Admin: the official start of the draft (draft_started_at = now); picking opens. Needs a saved order, and
    the order is fixed from here on. The scheduled start (draft_scheduled_start) is only a plan and isn't changed.
    Any admin can press it from the Draft tab."""
    require_admin(request, body.season)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        ensure_settings_row(cursor, body.season)
        rules = load_rules(cursor, body.season, for_update=True)
        if not rules["draft_order"]:
            raise HTTPException(409, "Save a draft order first.")
        if rules["draft_started_at"] or rules["draft_ended_at"]:
            raise HTTPException(409, "The draft has already started.")
        if count_picks(cursor, body.season):
            raise HTTPException(409, "This season already has picks on record. Reset the draft first.")
        cursor.execute("UPDATE Season_Settings SET draft_started_at = %s WHERE draft_season = %s",
                       (league_stamp(), body.season))
        connection.commit()

        await manager.broadcast({
                            "action": "pokemon_drafted"
                
        })
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
    return get_board(body.season)


@router.post("/draft/reset")
async def reset_draft(body: DraftResetRequest, request: Request):
    """Admin: start the season's draft over. Deletes every roster (Team), roster change (Team_Transaction) and
    trade (Trade) of the season, and clears the draft order and its official start and end. The rules and the
    scheduled dates stay."""
    require_admin(request, body.season)
    if body.confirm.strip() != body.season:
        raise HTTPException(400, f"Type the season name ({body.season}) to confirm.")

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        ensure_settings_row(cursor, body.season)
        load_rules(cursor, body.season, for_update=True)
        deleted = {}
        for table in ("Team", "Team_Transaction", "Trade"):
            cursor.execute(f"DELETE FROM `{table}` WHERE draft_season = %s", (body.season,))
            deleted[table] = cursor.rowcount
        cursor.execute(
            """
            UPDATE Season_Settings
            SET draft_order = NULL,
                draft_started_at = NULL,
                draft_ended_at = NULL
            WHERE draft_season = %s
            """,
            (body.season,)
        )
        connection.commit()

        await manager.broadcast({
                            "action": "pokemon_drafted"
                
                })
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
    return {**get_board(body.season), "deleted": deleted}


# ==================================================================================================
# Picks
# ==================================================================================================


@router.post("/draft/pick")
async def save_draft_pick(pick: DraftPickRequest, request: Request):
    """Draft a Pokemon for the team on the clock (an admin picks for whichever team is on the clock)."""
    actor = require_user(request, pick.draft_season)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    user = request.session.get("user")

    if not user:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated"
        )
    discord_id = user.get("discord_id")
    try:
        result = execute(cursor, pick.draft_season, actor, "pick",
                         {"pokemon_id": pick.pokemon_id, "team_id": pick.team_id})
        connection.commit()

        await manager.broadcast({
            "action": "pokemon_drafted",
            "discord_id": discord_id,

        })


    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()

    # Broadcast draft pick to all connected users
    await manager.broadcast({
        "action": "pokemon_drafted",
        "discord_id": result["discord_id"],
        "team_name": result["team_name"],
        "draft_season": pick.draft_season,
        "pokemon_id": pick.pokemon_id
    })

    return {"success": True, "pokemon_id": pick.pokemon_id, **result}


@router.post("/draft/undo")
async def undo_last_pick(body: DraftUndoRequest, request: Request):
    """Admin: take back the most recent pick, if nothing else has happened since (it must be the season's latest
    transaction, so the board and the log stay consistent). That team is on the clock again."""
    require_admin(request, body.season)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rules = load_rules(cursor, body.season, for_update=True)
        cursor.execute(
            """
            SELECT tt.row_id, tt.transaction_type, tt.primary_pokemon_id, ti.discord_id
            FROM Team_Transaction tt
            JOIN Team_Info ti ON ti.unique_id = tt.primary_team_id
            WHERE tt.draft_season = %s
            ORDER BY tt.row_id DESC
            LIMIT 1
            """,
            (body.season,)
        )
        last = cursor.fetchone()
        if not last or last["transaction_type"] != "pick":
            raise HTTPException(409, "The latest roster change isn't a pick, so it can't be undone here.")
        if not rules["draft_order"]:
            raise HTTPException(409, "This season has no draft order, so there is no draft to undo.")
        cursor.execute(
            "DELETE FROM Team WHERE discord_id = %s AND draft_season = %s AND pokemon_id = %s",
            (last["discord_id"], body.season, last["primary_pokemon_id"])
        )
        cursor.execute("DELETE FROM Team_Transaction WHERE row_id = %s", (last["row_id"],))
        # Undoing the last pick reopens the draft
        cursor.execute("UPDATE Season_Settings SET draft_ended_at = NULL WHERE draft_season = %s", (body.season,))
        connection.commit()


        await manager.broadcast({
                    "action": "pokemon_removed",
            
        
        })
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
    return get_board(body.season)
