"""Free Agents tab: the season's roster rules (edited on the Admin page), swaps, trades and the transaction log.

Swaps and accepted trades are roster transactions and run through transactions.py, which checks the phase,
the edit budget and the rules. The Draft tab uses POST /fa/swap too, for swapping a previous pick while on the
clock.
"""

import json

from fastapi import APIRouter, HTTPException, Request
from websocket_manager import manager
from auth_guard import current_user, get_db_connection, require_admin, require_user
from transactions import (
    CAPTAIN_CHECKS,
    COST_FIELDS,
    LEAGUE_TZ,
    OwnershipError,
    acting_team,
    edits_left,
    ensure_settings_row,
    execute,
    load_owners,
    load_pool,
    load_rules,
    preview_trade,
    rosters_from,
    rules_out,
    season_state,
    season_teams,
    league_iso,
    league_stamp,
)

from .free_agency_schema import FaSettingsUpdate, SwapRequest, TradeProposal

router = APIRouter()

# Rules that can't change once the season is locked (Season_Settings.locked, set on the Admin page).
# The two dates stay editable so an admin can fix them.
LOCKED_RULES = {
    "max_roster_size", "roster_points", "cost_field", "tier_limits", "captain_type", "min_captains",
    "fa_grace_days", "max_roster_edits",
}


def _user_or_none(request: Request, season: str) -> dict | None:
    try:
        return current_user(request, season)
    except HTTPException:
        return None


# ==================================================================================================
# Settings
# ==================================================================================================


@router.get("/fa/settings")
def read_settings(season: str):
    """The season's roster rules and where the season is (phase, draft clock, grace period). Public: the Draft
    page reads it too."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rules = load_rules(cursor, season)
        state = season_state(cursor, season, rules)
    finally:
        cursor.close()
        connection.close()
    return {
        "season": season,
        **rules_out(rules),
        **state,
        "cost_fields": list(COST_FIELDS),
        "captain_types": list(CAPTAIN_CHECKS),
    }


@router.put("/fa/settings")
def update_settings(body: FaSettingsUpdate, request: Request):
    require_admin(request, body.season)
    fields = body.model_dump(exclude_unset=True, exclude={"season"})

    if "cost_field" in fields and fields["cost_field"] not in COST_FIELDS:
        raise HTTPException(400, f"cost_field must be one of {', '.join(COST_FIELDS)}.")
    if fields.get("captain_type") and fields["captain_type"] not in CAPTAIN_CHECKS:
        raise HTTPException(400, f"captain_type must be one of {', '.join(CAPTAIN_CHECKS)}, or empty.")
    for not_null in ("max_roster_size", "cost_field", "min_captains", "fa_grace_days"):
        if not_null in fields and fields[not_null] is None:
            raise HTTPException(400, f"{not_null} can't be empty.")
    for key in ("draft_scheduled_start", "draft_scheduled_end"):
        if fields.get(key):
            # Stored in league time (plain DATETIME columns)
            when = fields[key]
            fields[key] = (when.astimezone(LEAGUE_TZ) if when.tzinfo else when).replace(tzinfo=None)
    if "tier_limits" in fields:
        fields["tier_limits"] = json.dumps([
            {"tiers": [t.strip().upper() for t in lim["tiers"] if t.strip()], "max": lim["max"]}
            for lim in fields["tier_limits"] or []
        ])

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        ensure_settings_row(cursor, body.season)
        rules = load_rules(cursor, body.season, for_update=True)
        locked_changes = sorted(LOCKED_RULES & fields.keys())
        if rules["locked"] and locked_changes:
            raise HTTPException(409, "The season's rules are locked (Admin page). Unlock them first to change: "
                                     + ", ".join(locked_changes))
        if fields:
            cursor.execute(
                f"UPDATE Season_Settings SET {', '.join(f'{k} = %s' for k in fields)} WHERE draft_season = %s",
                (*fields.values(), body.season)
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
    return read_settings(body.season)


# ==================================================================================================
# Status: every team's roster and edits, and the season's phase
# ==================================================================================================


@router.get("/fa/status")
def get_status(season: str, request: Request):
    user = _user_or_none(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rules = load_rules(cursor, season)
        state = season_state(cursor, season, rules)
        teams = season_teams(cursor, season)
        rosters = rosters_from(load_owners(cursor, season))
        pool = load_pool(cursor, season, rules["cost_field"])
        team_rows = [
            {
                "team_id": t["team_id"],
                "team_name": t["team_name"],
                "discord_id": t["discord_id"],
                "discord_name": t["discord_name"],
                "role": t["role"],
                "roster": sorted(rosters.get(t["team_id"], set())),
                "points": sum(pool[p]["points"] for p in rosters.get(t["team_id"], set()) if p in pool),
                "edits_left": edits_left(cursor, season, rules, t["team_id"]),
            }
            for t in teams.values()
            if t["role"] != "Guest"
        ]
    finally:
        cursor.close()
        connection.close()

    mine = next((t for t in team_rows if user and t["discord_id"] == user["discord_id"]), None)
    return {
        "season": season,
        **state,
        "my_team_id": mine["team_id"] if mine else None,
        "teams": team_rows,
        # Points per Pokemon under this season's cost_field, so the page shows the same numbers the server checks
        "points": {p: v["points"] for p, v in pool.items()},
    }


# ==================================================================================================
# Swaps
# ==================================================================================================


@router.post("/fa/swap")
async def swap(body: SwapRequest, request: Request):
    """Drop one or more Pokemon and sign the same number of free agents, as one transaction. During the draft
    this is the on-the-clock swap of a previous pick."""
    actor = require_user(request, body.season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        result = execute(cursor, body.season, actor, "swap",
                         {"swaps": [s.model_dump() for s in body.swaps], "team_id": body.team_id})
        connection.commit()

        await manager.broadcast({
                                    "action": "pokemon_traded",

                        
                        })
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
    return {"success": True, **result}


# ==================================================================================================
# Trades
# ==================================================================================================


def _trade_out(row: dict, teams: dict[int, dict]) -> dict:
    def name(team_id):
        team = teams.get(team_id)
        return (team["team_name"] or team["discord_name"]) if team else None

    out = dict(row)
    for key in ("proposer_gives", "recipient_gives"):
        value = out[key]
        out[key] = json.loads(value) if isinstance(value, (str, bytes, bytearray)) else value
    for key in ("created_at", "resolved_at"):
        out[key] = league_iso(out[key])
    out["proposer_team"] = name(row["proposer_team_id"])
    out["recipient_team"] = name(row["recipient_team_id"])
    return out


def _get_trade(cursor, trade_id: int, *, for_update: bool = False) -> dict:
    cursor.execute("SELECT * FROM Trade WHERE trade_id = %s" + (" FOR UPDATE" if for_update else ""), (trade_id,))
    trade = cursor.fetchone()
    if not trade:
        raise HTTPException(404, "Trade not found.")
    return trade


@router.get("/fa/trades")
def list_trades(season: str, request: Request):
    """Trades involving the user's team (admins: every trade), pending first, then the latest 50 others."""
    user = require_user(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        teams = season_teams(cursor, season)
        cursor.execute(
            """
            SELECT * FROM Trade
            WHERE draft_season = %s
            ORDER BY status = 'pending' DESC, trade_id DESC
            """,
            (season,)
        )
        rows = cursor.fetchall()
    finally:
        cursor.close()
        connection.close()

    

    if user["role"] != "Admin":
        own = {t for t, row in teams.items() if row["discord_id"] == user["discord_id"]}
        rows = [r for r in rows if r["proposer_team_id"] in own or r["recipient_team_id"] in own]
    pending = [r for r in rows if r["status"] == "pending"]
    others = [r for r in rows if r["status"] != "pending"][:50]
    return {"trades": [_trade_out(r, teams) for r in pending + others]}


@router.post("/fa/trades")
def propose_trade(body: TradeProposal, request: Request):
    """Propose a trade. It is checked against the rosters and rules now, and again when it's accepted."""
    actor = require_user(request, body.season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        teams = season_teams(cursor, body.season)
        proposer = acting_team(teams, actor, body.team_id)
        if body.recipient_team_id not in teams or teams[body.recipient_team_id]["role"] == "Guest":
            raise HTTPException(404, "That team is not in this season.")
        if body.recipient_team_id == proposer:
            raise HTTPException(400, "A team can't trade with itself.")
        preview_trade(cursor, body.season, proposer, body.recipient_team_id, body.proposer_gives, body.recipient_gives)
        cursor.execute(
            """
            INSERT INTO Trade (draft_season, proposer_team_id, recipient_team_id, proposer_gives, recipient_gives,
                               created_by, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (body.season, proposer, body.recipient_team_id, json.dumps(body.proposer_gives),
             json.dumps(body.recipient_gives), actor["discord_id"], league_stamp())
        )
        trade_id = cursor.lastrowid
        connection.commit()

        return _trade_out(_get_trade(cursor, trade_id), teams)
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def _resolve(trade_id: int, request: Request, action: str) -> dict:
    """accept (recipient), reject (recipient) or cancel (proposer); admins may do any of them."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        season = _get_trade(cursor, trade_id)["draft_season"]
        actor = require_user(request, season)
        # Lock the season first (as every transaction does), then the trade, so two requests can't deadlock
        load_rules(cursor, season, for_update=True)
        trade = _get_trade(cursor, trade_id, for_update=True)
        if trade["status"] != "pending":
            raise HTTPException(409, f"This trade is already {trade['status']}.")
        teams = season_teams(cursor, season)
        side = "proposer_team_id" if action == "cancel" else "recipient_team_id"
        team = teams.get(trade[side])
        if actor["role"] != "Admin" and (not team or team["discord_id"] != actor["discord_id"]):
            who = "the team that proposed it" if action == "cancel" else "the team it was offered to"
            raise HTTPException(403, f"Only {who} or an admin can {action} this trade.")

        status = {"accept": "accepted", "reject": "rejected", "cancel": "cancelled"}[action]
        result = {}
        if action == "accept":
            try:
                result = execute(cursor, season, actor, "trade", {"trade": trade})
            except OwnershipError:
                # The rosters changed since it was proposed: it can't happen as proposed
                cursor.execute(
                    "UPDATE Trade SET status = 'invalidated', resolved_by = %s, resolved_at = %s WHERE trade_id = %s",
                    (actor["discord_id"], league_stamp(), trade_id)
                )
                connection.commit()
                raise
        cursor.execute(
            "UPDATE Trade SET status = %s, resolved_by = %s, resolved_at = %s WHERE trade_id = %s",
            (status, actor["discord_id"], league_stamp(), trade_id)
        )
        connection.commit()
        return {**_trade_out(_get_trade(cursor, trade_id), teams), "transaction_id": result.get("transaction_id")}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.post("/fa/trades/{trade_id}/accept")
def accept_trade(trade_id: int, request: Request):
    return _resolve(trade_id, request, "accept")


@router.post("/fa/trades/{trade_id}/reject")
def reject_trade(trade_id: int, request: Request):
    return _resolve(trade_id, request, "reject")


@router.post("/fa/trades/{trade_id}/cancel")
def cancel_trade(trade_id: int, request: Request):
    return _resolve(trade_id, request, "cancel")


# ==================================================================================================
# Transaction log
# ==================================================================================================


@router.get("/fa/transactions")
def list_transactions(season: str, team_id: int | None = None):
    """Every roster change in the season, newest first (optionally one team's)."""
    query = """
        SELECT tt.row_id, tt.transaction_id, tt.trade_id, tt.transaction_type,
               tt.primary_team_id, pt.team_name AS primary_team,
               tt.primary_pokemon_id, pp.name AS primary_pokemon,
               tt.secondary_team_id, st.team_name AS secondary_team,
               tt.secondary_pokemon_id, sp.name AS secondary_pokemon,
               tt.counts_against_limit, tt.created_at, actor.discord_name AS created_by
        FROM Team_Transaction tt
        LEFT JOIN Team_Info pt ON pt.unique_id = tt.primary_team_id
        LEFT JOIN Team_Info st ON st.unique_id = tt.secondary_team_id
        LEFT JOIN Pokemon pp ON pp.draft_season = tt.draft_season AND pp.pokemon_id = tt.primary_pokemon_id
        LEFT JOIN Pokemon sp ON sp.draft_season = tt.draft_season AND sp.pokemon_id = tt.secondary_pokemon_id
        LEFT JOIN Team_Info actor ON actor.discord_id = tt.created_by_discord_id AND actor.draft_season = tt.draft_season
        WHERE tt.draft_season = %s
    """
    params: list = [season]
    if team_id is not None:
        query += " AND (tt.primary_team_id = %s OR tt.secondary_team_id = %s)"
        params += [team_id, team_id]
    query += " ORDER BY tt.row_id DESC LIMIT 500"

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(query, params)
        rows = cursor.fetchall()
    finally:
        cursor.close()
        connection.close()
    for row in rows:
        row["created_at"] = league_iso(row["created_at"])
        row["counts_against_limit"] = bool(row["counts_against_limit"])
    return {"transactions": rows}
